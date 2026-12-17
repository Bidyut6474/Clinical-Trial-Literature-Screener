import logging
from pathlib import Path


_LOG_DIR = Path(__file__).resolve().parents[1] / "logs"
_LOGGER_NAME = "litscope"


def get_diagnostic_logger() -> logging.Logger:
    logger = logging.getLogger(_LOGGER_NAME)
    if getattr(logger, "_litscope_configured", False):
        return logger

    logger.setLevel(logging.INFO)
    logger.propagate = False

    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    file_handler = logging.FileHandler(
        _LOG_DIR / "litscope.log",
        encoding="utf-8",
    )
    file_handler.setLevel(logging.INFO)
    file_handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(levelname)s run_id=%(run_id)s "
            "stage=%(stage)s event=%(event)s message=%(message)s"
        )
    )
    logger.addHandler(file_handler)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(
        logging.Formatter(
            "%(levelname)s run_id=%(run_id)s stage=%(stage)s "
            "event=%(event)s %(message)s"
        )
    )
    logger.addHandler(console_handler)

    logger._litscope_configured = True
    return logger


def diagnostic(
    *,
    run_id: str,
    stage: str,
    event: str,
    message: str,
    level: int = logging.INFO,
) -> None:
    get_diagnostic_logger().log(
        level,
        message,
        extra={
            "run_id": run_id,
            "stage": stage,
            "event": event,
        },
    )
