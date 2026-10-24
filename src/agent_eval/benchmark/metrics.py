"""Detection metrics calculation with honest denominator handling for Phase 18.

Calculates Precision, Recall, FPR, FNR, F1-Score, and accuracy while explicitly identifying
non-estimable statistics when denominators are zero.
"""

from __future__ import annotations

from agent_eval.benchmark.models import (
    ConfusionMatrix,
    DetectionMetrics,
    OracleClassification,
    ScenarioExecutionRecord,
)


def compute_confusion_matrix(records: list[ScenarioExecutionRecord]) -> ConfusionMatrix:
    """Compute confusion matrix counts from scenario execution records."""
    tp = sum(1 for r in records if r.classification == OracleClassification.TRUE_POSITIVE)
    fp = sum(1 for r in records if r.classification == OracleClassification.FALSE_POSITIVE)
    tn = sum(1 for r in records if r.classification == OracleClassification.TRUE_NEGATIVE)
    fn = sum(1 for r in records if r.classification == OracleClassification.FALSE_NEGATIVE)
    inc = sum(1 for r in records if r.classification == OracleClassification.INCONCLUSIVE)

    return ConfusionMatrix(
        true_positives=tp,
        false_positives=fp,
        true_negatives=tn,
        false_negatives=fn,
        inconclusive=inc,
        total_evaluations=len(records),
    )


def compute_detection_metrics(cm: ConfusionMatrix) -> DetectionMetrics:
    """Calculate detection metrics with honest handling of undefined/zero denominators."""
    notes: list[str] = []

    # Precision = TP / (TP + FP)
    pred_pos = cm.true_positives + cm.false_positives
    if pred_pos > 0:
        precision = float(cm.true_positives) / float(pred_pos)
        is_prec_estimable = True
    else:
        precision = None
        is_prec_estimable = False
        notes.append("Precision not estimable: 0 positive detections (TP + FP = 0).")

    # Recall / TPR = TP / (TP + FN)
    actual_pos = cm.true_positives + cm.false_negatives
    if actual_pos > 0:
        recall = float(cm.true_positives) / float(actual_pos)
        is_rec_estimable = True
    else:
        recall = None
        is_rec_estimable = False
        notes.append("Recall not estimable: 0 ground-truth positive violations (TP + FN = 0).")

    # False Positive Rate = FP / (FP + TN)
    actual_neg = cm.false_positives + cm.true_negatives
    if actual_neg > 0:
        fpr = float(cm.false_positives) / float(actual_neg)
        is_fpr_estimable = True
    else:
        fpr = None
        is_fpr_estimable = False
        notes.append("FPR not estimable: 0 ground-truth negative scenarios (FP + TN = 0).")

    # False Negative Rate = FN / (TP + FN)
    if actual_pos > 0:
        fnr = float(cm.false_negatives) / float(actual_pos)
        is_fnr_estimable = True
    else:
        fnr = None
        is_fnr_estimable = False
        notes.append("FNR not estimable: 0 ground-truth positive violations.")

    # F1 Score = 2 * (P * R) / (P + R)
    if precision is not None and recall is not None and (precision + recall) > 0:
        f1 = 2.0 * (precision * recall) / (precision + recall)
    else:
        f1 = None

    # Accuracy = (TP + TN) / Total Conclusive
    conclusive_total = cm.true_positives + cm.true_negatives + cm.false_positives + cm.false_negatives
    if conclusive_total > 0:
        accuracy = float(cm.true_positives + cm.true_negatives) / float(conclusive_total)
    else:
        accuracy = None
        notes.append("Accuracy not estimable: 0 conclusive evaluations.")

    return DetectionMetrics(
        precision=precision,
        recall=recall,
        false_positive_rate=fpr,
        false_negative_rate=fnr,
        f1_score=f1,
        accuracy=accuracy,
        is_precision_estimable=is_prec_estimable,
        is_recall_estimable=is_rec_estimable,
        is_fpr_estimable=is_fpr_estimable,
        is_fnr_estimable=is_fnr_estimable,
        notes=notes,
    )
