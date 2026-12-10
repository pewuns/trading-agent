"""Reporting side effects for closed signals."""


def report_closed_signal(
    *, signal_id, outcome, signal, append_archive, log_trade_outcome, logger,
):
    """Emit the existing close archive, trade log, and informational log."""
    append_archive("closed", signal)
    log_trade_outcome(signal_id, outcome, signal.get("r_multiple", 0.0))
    logger.info(
        f"Zamknięto sygnał {signal['name']} {signal['direction']} - {outcome} "
        f"(R={signal.get('r_multiple', 0):.2f}, MAE={signal['mae_percent']:.2f}%, "
        f"MFE={signal['mfe_percent']:.2f}%)"
    )
