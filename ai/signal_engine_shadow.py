"""Independent, observational Signal Engine shadow evaluation."""

def compute_signal_engine_shadow(
    main_data,
    *,
    pandas_module,
    signal_engine_module,
    logger,
):
    """Evaluate the shadow model without influencing production decisions.

    Dependencies are injected so the agent can keep its optional-import
    behavior and tests can exercise this boundary without external services.
    """
    prices = main_data.get("prices") or []
    # Require enough history for Kalman, ATR(10), Supertrend, RSI(14),
    # and volume(20) convergence; shorter inputs are not meaningful.
    if len(prices) < 30:
        return None

    try:
        dataframe = pandas_module.DataFrame({
            "close": prices,
            "high": main_data.get("highs") or prices,
            "low": main_data.get("lows") or prices,
            "volume": main_data.get("volumes") or [0] * len(prices),
        })
        signal_frame = signal_engine_module.generate_signals(dataframe)
        latest_signal = signal_frame["signal"].iloc[-1]
        if not isinstance(latest_signal, str):
            return {"direction": None, "tier": None}

        direction = "LONG" if latest_signal.startswith("BUY") else "SHORT"
        tier = "strong" if latest_signal.endswith("+") else "normal"
        return {"direction": direction, "tier": tier}
    except Exception as error:
        logger.warning(f"Signal Engine (model-cień) zwrócił błąd: {error}")
        return None
