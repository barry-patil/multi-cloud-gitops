# Multi-Cloud GitOps with AIOps

Running workloads across AWS and GCP simultaneously is something I got into at NCS, where we had a hard requirement to avoid single-cloud lock-in. This repo is the GitOps setup that makes that manageable without it becoming a maintenance nightmare.

ArgoCD handles the multi-cluster deployments via ApplicationSets. Flux handles infrastructure reconciliation within each cluster. The two tools have different strengths and work well alongside each other — ArgoCD for the app layer, Flux for the platform layer.

The AIOps piece came out of a separate problem: with workloads spread across two clouds, incidents are harder to correlate. The anomaly detector feeds CloudWatch metrics into a SageMaker endpoint and alerts when something deviates from the learned baseline. It reduced MTTR considerably because it caught issues before they turned into pages.

## Structure

```
argocd/
  projects/     — RBAC and resource boundaries per environment
  appsets/      — ApplicationSet for deploying all microservices to both clusters
  apps/         — Individual app definitions

flux/
  clusters/
    aws/        — Kustomizations for EKS
    gcp/        — Kustomizations for GKE
  sources/      — GitRepository and HelmRepository sources

aiops/
  sagemaker/    — Training job config and model artifacts
  lambda/       — Anomaly detection function on 5-minute schedule

terraform/
  aws/          — EKS, ECR, SageMaker endpoint
  gcp/          — GKE cluster
```

## How the multi-cluster deployment works

The ApplicationSet generator uses a matrix: one axis is the list of services (scanned from the `services/` directory), the other is the list of clusters. Every service gets deployed to every cluster automatically when a new directory is added. Helm value files are environment-specific — `values-aws.yaml` and `values-gcp.yaml` let you configure resource limits and replicas differently per cloud.

ArgoCD's self-heal is on, so if someone manually changes something in either cluster it gets corrected on the next sync cycle. This caught a few accidental `kubectl edit` changes during incidents.

## AIOps anomaly detection

The Lambda function runs every 5 minutes. It fetches the last 30 minutes of CloudWatch metrics, sends them to the SageMaker Random Cut Forest endpoint, and alerts via SNS if the anomaly score exceeds 0.7.

The model is retrained weekly on 30 days of historical data. This handles gradual drift (new traffic patterns after a feature launch) without generating false positives.

To deploy the SageMaker endpoint:
```bash
cd aiops/sagemaker
python train.py --data-bucket your-metrics-bucket --model-output s3://your-bucket/model/
```

## Rollback

With ArgoCD self-heal enabled, rollback is just reverting the Git commit. ArgoCD picks up the change within the sync interval and reconciles both clusters.

For urgent rollbacks:
```bash
argocd app rollback <app-name> --revision <previous-sha>
```

## Prerequisites

- ArgoCD installed on both clusters with cross-cluster access configured
- Flux bootstrapped via `flux bootstrap github`
- SageMaker endpoint running (deploy via `terraform/aws`)
- Clusters registered in ArgoCD with service account credentials

---

## Architecture

The full architecture diagram is in [architecture.drawio](./architecture.drawio). Open it at [app.diagrams.net](https://app.diagrams.net) — File → Open from Device → select the file.
