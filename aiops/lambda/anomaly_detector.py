"""
Calls the SageMaker anomaly detection endpoint with CloudWatch metrics
and triggers PagerDuty/Slack alerts when something looks off.

Runs on a 5-minute EventBridge schedule.
"""

import boto3
import json
import os
import logging
import numpy as np
from datetime import datetime, timezone, timedelta

logger = logging.getLogger()
logger.setLevel(logging.INFO)

cloudwatch = boto3.client("cloudwatch")
sagemaker_runtime = boto3.client("sagemaker-runtime")
sns = boto3.client("sns")


def fetch_metric(namespace, metric_name, dimensions, minutes=30):
    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=minutes)
    response = cloudwatch.get_metric_statistics(
        Namespace=namespace,
        MetricName=metric_name,
        Dimensions=dimensions,
        StartTime=start,
        EndTime=end,
        Period=60,
        Statistics=["Average"],
    )
    points = sorted(response["Datapoints"], key=lambda d: d["Timestamp"])
    return [p["Average"] for p in points]


def detect_anomaly(values):
    if len(values) < 5:
        return False, 0.0

    payload = json.dumps({"instances": [{"features": values}]})
    response = sagemaker_runtime.invoke_endpoint(
        EndpointName=os.environ["SAGEMAKER_ENDPOINT"],
        ContentType="application/json",
        Body=payload,
    )
    result = json.loads(response["Body"].read())
    score = result["predictions"][0]["anomaly_score"]
    # Scores above 0.7 indicate anomalous behavior
    return score > 0.7, score


def handler(event, context):
    metrics_to_check = [
        {
            "namespace": "AWS/EKS",
            "metric": "pod_cpu_utilization",
            "dimensions": [{"Name": "ClusterName", "Value": os.environ.get("CLUSTER_NAME", "pratik-prod")}],
            "label": "EKS CPU utilization",
        },
        {
            "namespace": "AWS/ApplicationELB",
            "metric": "TargetResponseTime",
            "dimensions": [{"Name": "LoadBalancer", "Value": os.environ.get("ALB_NAME", "")}],
            "label": "ALB response time",
        },
    ]

    alerts = []
    for m in metrics_to_check:
        values = fetch_metric(m["namespace"], m["metric"], m["dimensions"])
        is_anomaly, score = detect_anomaly(values)
        if is_anomaly:
            alerts.append({"metric": m["label"], "score": round(score, 3), "recent_values": values[-5:]})
            logger.warning(f"Anomaly detected — {m['label']}: score={score:.3f}")

    if alerts:
        message = f"AIOps anomaly alert at {datetime.now(timezone.utc).isoformat()}\n\n"
        for a in alerts:
            message += f"Metric: {a['metric']}\nAnomaly score: {a['score']}\nRecent values: {a['recent_values']}\n\n"

        sns.publish(
            TopicArn=os.environ["ALERT_TOPIC_ARN"],
            Subject="AIOps Anomaly Detected",
            Message=message,
        )

    return {"alerts_triggered": len(alerts), "details": alerts}
