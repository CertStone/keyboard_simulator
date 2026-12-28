"""Command line interface for the keyboard simulator."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
from typing import Optional

from . import config as cfg
from .backends import (
    AUTO_BACKEND,
    BackendError,
    UnicodeFallback,
    create_backend,
    list_backend_names,
    list_backend_statuses,
)
from .backends.providers.viiper_manager import (
    VIIPER_VERSION,
    ViiperServerManager,
    download_viiper,
)
from .config import ConfigError
from .logging_config import disable_logging, setup_logging
from .simulator import KeyboardSimulator, SimulatorHooks
from .tasks import build_plan


def _positive_float(value: str) -> float:
    result = float(value)
    if result < 0:
        raise argparse.ArgumentTypeError("必须是非负数值")
    return result


def _positive_int(value: str) -> int:
    result = int(value)
    if result < 0:
        raise argparse.ArgumentTypeError("必须是非负整数")
    return result


def _build_config_from_args(args: argparse.Namespace) -> cfg.Config:
    if args.config:
        return cfg.load(Path(args.config))

    delay = args.delay if args.delay is not None else 0.01
    countdown = args.countdown if args.countdown is not None else 5

    if args.text is not None:
        return cfg.TextConfig(
            text_to_type=args.text,
            delay_between_keystrokes=delay,
            countdown_before_start=countdown,
        )

    if args.file is not None:
        output = Path(args.file).name if not args.output else args.output
        return cfg.FileConfig(
            file_path=Path(args.file),
            target_os=args.target_os,
            output_filename=output,
            delay_between_keystrokes=delay,
            countdown_before_start=countdown,
        )

    raise argparse.ArgumentError(None, "必须提供 --config 或 --text / --file")


def _print_backends(*, viiper_addr: Optional[str] = None) -> None:
    statuses = list_backend_statuses(viiper_addr=viiper_addr)
    print("可用后端列表:")
    for item in statuses:
        flag = "可用" if item.available else "不可用"
        print(f"  - {item.name:14s} [{flag}] {item.display_name}")
        print(f"      原因: {item.reason}")


def parse_args(argv: Optional[list[str]] = None) -> argparse.Namespace:
    backend_choices = list_backend_names(include_meta=True)
    parser = argparse.ArgumentParser(description="跨设备键盘模拟输入工具")
    parser.add_argument("--config", type=str, help="配置文件路径 (JSON)")
    parser.add_argument("--text", type=str, help="直接输入要模拟的文本")
    parser.add_argument("--file", type=str, help="要传输的文件路径")
    parser.add_argument(
        "--target-os",
        type=str,
        choices=["windows", "linux"],
        default="linux",
        help="文件传输目标操作系统",
    )
    parser.add_argument("--output", type=str, help="目标机器上的输出文件名")
    parser.add_argument("--delay", type=_positive_float, help="按键间隔 (秒)")
    parser.add_argument("--countdown", type=_positive_int, help="启动前倒计时 (秒)")
    parser.add_argument(
        "--backend",
        choices=backend_choices,
        default=AUTO_BACKEND,
        help=(
            "选择键盘后端实现 (默认 auto：优先 virtual-hid，不可用时自动回退到 sendinput)"
        ),
    )
    parser.add_argument(
        "--unicode-fallback",
        choices=[policy.value for policy in UnicodeFallback],
        default=UnicodeFallback.SENDINPUT.value,
        help=(
            "虚拟 HID 遇到非 ASCII 字符时的处理策略: "
            "sendinput (默认，回退至 SendInput Unicode 并提示带 injected 标志)、"
            "skip (跳过)、error (报错)"
        ),
    )
    parser.add_argument(
        "--input-method",
        choices=["auto", "scancode", "unicode"],
        default="auto",
        help="SendInput 后端输入模式 (默认 auto：ASCII 硬件扫描码 + 非 ASCII 自动 Unicode)",
    )
    parser.add_argument(
        "--viiper-addr",
        type=str,
        default=None,
        help="VIIPER TCP API 地址，格式 host:port (默认 127.0.0.1:3242 或环境变量 VIIPER_ADDR)",
    )
    parser.add_argument(
        "--start-viiper",
        action="store_true",
        help="运行前自动启动本地 VIIPER 服务（绑定 127.0.0.1），任务结束后自动停止",
    )
    parser.add_argument(
        "--download-viiper",
        action="store_true",
        help=f"下载官方 VIIPER ({VIIPER_VERSION}) 到程序目录并校验 SHA-256",
    )
    parser.add_argument(
        "--list-backends",
        action="store_true",
        help="检测并列出所有后端的可用状态及原因后退出",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        default="INFO",
        help="设置日志记录级别",
    )
    parser.add_argument(
        "--log", action="store_true", help="启用文件和控制台日志记录"
    )
    return parser.parse_args(argv)


def main(argv: Optional[list[str]] = None) -> None:
    args = parse_args(argv)
    if args.log:
        setup_logging(log_level=args.log_level)
    else:
        disable_logging()

    if args.download_viiper:
        try:
            dest = download_viiper()
            print(f"已下载并校验 VIIPER ({VIIPER_VERSION}): {dest}")
        except BackendError as exc:
            raise SystemExit(f"错误: {exc}") from exc
        has_task = bool(
            args.config or args.text is not None or args.file is not None or args.list_backends
        )
        if not has_task:
            return

    if args.list_backends:
        _print_backends(viiper_addr=args.viiper_addr)
        return

    logger = logging.getLogger(__name__)
    viiper_manager: Optional[ViiperServerManager] = None

    try:
        logger.info("正在从参数构建配置...")
        config = _build_config_from_args(args)
        logger.debug("构建的配置: %s", config)

        logger.info("正在构建任务计划...")
        plan = build_plan(config)
        logger.debug("构建的计划包含 %d 个任务", len(plan.tasks))

        if args.start_viiper:
            viiper_manager = ViiperServerManager(addr=args.viiper_addr)
            status_msg = viiper_manager.start()
            logger.info("%s", status_msg)
            print(status_msg)

        logger.info("正在解析后端: %s", args.backend)
        resolved = create_backend(
            args.backend,
            unicode_fallback=args.unicode_fallback,
            input_method=args.input_method,
            viiper_addr=args.viiper_addr,
        )
        if resolved.fallback_reason:
            notice = (
                f"提示: virtual-hid 不可用 ({resolved.fallback_reason})，"
                f"已自动回退到 {resolved.selected} 后端。"
            )
            logger.warning(notice)
            print(notice)
        else:
            logger.info("已选中后端: %s", resolved.selected)

        status_messages = {
            "running": "开始模拟输入，请勿操作键鼠...",
            "paused": "已暂停模拟。",
            "completed": "模拟输入已完成。",
            "stopped": "模拟输入已停止。",
        }

        def _on_countdown(seconds_left: int) -> None:
            logger.info("%d 秒后开始...", seconds_left)
            print(f"{seconds_left} 秒后开始，请将光标切换到目标窗口...", flush=True)

        def _on_status(status: str) -> None:
            logger.info("状态更新: %s", status)
            msg = status_messages.get(status)
            if msg:
                print(msg, flush=True)

        hooks = SimulatorHooks(
            on_countdown=_on_countdown,
            on_status=_on_status,
        )

        simulator = KeyboardSimulator(resolved.backend, hooks)

        logger.info("开始执行模拟...")
        simulator.run_plan(plan)
        logger.info("模拟执行完毕。")

    except (ConfigError, BackendError, argparse.ArgumentError, ValueError) as exc:
        logger.error("配置、参数或后端错误: %s", exc, exc_info=True)
        raise SystemExit(f"错误: {exc}") from exc
    except Exception as exc:
        logger.critical("发生未预料的严重错误: %s", exc, exc_info=True)
        raise SystemExit(f"严重错误: {exc}") from exc
    finally:
        if viiper_manager is not None:
            viiper_manager.stop()


if __name__ == "__main__":  # pragma: no cover
    main()
