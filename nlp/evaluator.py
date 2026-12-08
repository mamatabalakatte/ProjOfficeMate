"""
Comprehensive Model Evaluation Engine for OfficeMate 2.0
CSE472 Deep Learning for NLP - Model Evaluation
Evaluates TF-IDF Baseline, PyTorch Bi-LSTM, and TensorFlow/Keras Bi-LSTM on Test Set.
Computes real Accuracy, Precision, Recall, F1, and Confusion Matrices.
"""

import os
import json
from typing import Dict, Any, List
from sklearn.metrics import accuracy_score, precision_recall_fscore_support, confusion_matrix
from nlp.dataset import get_train_val_test_splits
from nlp.tfidf_baseline import TfidfBaselineClassifier
from nlp.bilstm_model import BiLSTMPipeline
from nlp.keras_bilstm_model import KerasBiLSTMPipeline
from db.database import execute_insert

METRICS_FILE = os.path.join(os.path.dirname(os.path.dirname(__file__)), "data", "model_evaluation_metrics.json")


def _evaluate_classifier(
    classifier: Any,
    name: str,
    test_texts: List[str],
    y_true_dept: List[str],
    y_true_intent: List[str],
    classes: List[str],
) -> Dict[str, Any]:
    """Run inference over test_texts and compute classification & routing metrics."""
    y_pred_dept = []
    y_pred_intent = []
    for text in test_texts:
        res = classifier.predict(text)
        y_pred_dept.append(res["department"])
        y_pred_intent.append(res["intent"])

    acc = float(accuracy_score(y_true_dept, y_pred_dept))
    p_macro, r_macro, f1_macro, _ = precision_recall_fscore_support(
        y_true_dept, y_pred_dept, average="macro", zero_division=0
    )
    p_weight, r_weight, f1_weight, _ = precision_recall_fscore_support(
        y_true_dept, y_pred_dept, average="weighted", zero_division=0
    )
    cm = confusion_matrix(y_true_dept, y_pred_dept, labels=classes).tolist()
    intent_acc = float(accuracy_score(y_true_intent, y_pred_intent))

    return {
        "name": name,
        "accuracy": round(acc, 4),
        "precision_macro": round(float(p_macro), 4),
        "precision_weighted": round(float(p_weight), 4),
        "recall_macro": round(float(r_macro), 4),
        "recall_weighted": round(float(r_weight), 4),
        "f1_macro": round(float(f1_macro), 4),
        "f1_weighted": round(float(f1_weight), 4),
        "intent_accuracy": round(intent_acc, 4),
        "ticket_routing_accuracy": round(acc, 4),
        "confusion_matrix": cm,
    }


def evaluate_models() -> Dict[str, Any]:
    _, _, test_data = get_train_val_test_splits()
    y_true_dept = [d["dept"] for d in test_data]
    y_true_intent = [d["intent"] for d in test_data]
    test_texts = [d["text"] for d in test_data]
    classes = ["HR", "IT", "ADMIN"]

    tfidf = TfidfBaselineClassifier()
    tfidf.load()

    bilstm = BiLSTMPipeline()
    bilstm.load()

    keras_bilstm = KerasBiLSTMPipeline()
    keras_bilstm.load()

    model_specs = [
        ("TF_IDF_Baseline", tfidf, "TF-IDF + Logistic Regression Baseline"),
        ("BiLSTM_DeepLearning", bilstm, "Bidirectional LSTM (PyTorch Neural Network)"),
        ("Keras_BiLSTM_DeepLearning", keras_bilstm, "Bidirectional LSTM (TensorFlow/Keras)"),
    ]

    evaluated_models: Dict[str, Any] = {}
    for key, clf, display_name in model_specs:
        evaluated_models[key] = _evaluate_classifier(
            clf, display_name, test_texts, y_true_dept, y_true_intent, classes
        )

    results = {
        "dataset_summary": {
            "test_sample_count": len(test_data),
            "classes": classes,
        },
        "models": evaluated_models,
    }

    os.makedirs(os.path.dirname(METRICS_FILE), exist_ok=True)
    with open(METRICS_FILE, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2)

    try:
        for m in evaluated_models.values():
            execute_insert(
                """INSERT INTO model_eval_runs (model_name, accuracy, precision, recall, f1_score, confusion_matrix_json)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (
                    m["name"],
                    m["accuracy"],
                    m["precision_macro"],
                    m["recall_macro"],
                    m["f1_macro"],
                    json.dumps(m["confusion_matrix"]),
                ),
            )
    except Exception as e:
        print(f"Warning: could not write evaluation to DB: {e}")

    return results


def get_latest_metrics() -> Dict[str, Any]:
    if not os.path.exists(METRICS_FILE):
        return evaluate_models()
    with open(METRICS_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


if __name__ == "__main__":
    res = evaluate_models()
    print("=== MODEL EVALUATION REPORT (Actual Metrics) ===")
    for _, m in res["models"].items():
        print(f"\nModel: {m['name']}")
        print(f"  Accuracy:                {m['accuracy']:.2%}")
        print(f"  F1-Score (Macro):        {m['f1_macro']:.2%}")
        print(f"  Precision (Macro):       {m['precision_macro']:.2%}")
        print(f"  Recall (Macro):          {m['recall_macro']:.2%}")
        print(f"  Ticket Routing Accuracy: {m['ticket_routing_accuracy']:.2%}")
        print(f"  Confusion Matrix:        {m['confusion_matrix']}")
