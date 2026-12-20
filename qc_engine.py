def evaluate_spirometry(measurements: dict) -> dict:
    fev1 = measurements.get("fev1_l")
    fvc = measurements.get("fvc_l")
    fev1_pred = measurements.get("fev1_pred_l")
    fvc_pred = measurements.get("fvc_pred_l")
    be_vol = measurements.get("be_vol_ml", 80)
    fet = measurements.get("fet_s", 6.5)
    rep_fev1 = measurements.get("repeatability_fev1_ml", 100)

    ratio = round((fev1 / fvc), 3) if fev1 and fvc and fvc > 0 else None
    fev1_pct = round((fev1 / fev1_pred) * 100, 1) if fev1 and fev1_pred else None
    fvc_pct = round((fvc / fvc_pred) * 100, 1) if fvc and fvc_pred else None

    if be_vol <= 100 and fet >= 6.0 and rep_fev1 <= 150:
        grade = "A"
    elif be_vol <= 150 and fet >= 6.0 and rep_fev1 <= 200:
        grade = "B"
    elif be_vol <= 150 and fet >= 4.0 and rep_fev1 <= 250:
        grade = "C"
    elif fet >= 3.0:
        grade = "D"
    else:
        grade = "F"

    pattern = "Indeterminate"
    if ratio is not None and fvc_pct is not None:
        obstructive = ratio < 0.70
        restrictive_suspect = fvc_pct < 80.0
        if obstructive and restrictive_suspect:
            pattern = "Mixed (Obstructive + Possible Restrictive)"
        elif obstructive:
            pattern = "Obstructive"
        elif restrictive_suspect:
            pattern = "Possible Restrictive (confirm with TLC)"
        else:
            pattern = "Normal"

    return {
        "fev1_fvc_ratio": ratio,
        "fev1_pct_pred": fev1_pct,
        "fvc_pct_pred": fvc_pct,
        "qc_grade": grade,
        "pattern": pattern,
    }
