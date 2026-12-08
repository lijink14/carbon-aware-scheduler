# Carbon-Aware Cloud Scheduler

[![ci](https://github.com/lijink14/carbon-aware-scheduler/actions/workflows/ci.yml/badge.svg)](https://github.com/lijink14/carbon-aware-scheduler/actions/workflows/ci.yml)

A digital twin of a cloud data centre that decides **when** to run compute work so it lands on solar and
wind power instead of a carbon-heavy grid. A reinforcement-learning agent (PPO) proposes an action every
hour, deterministic guardrails keep it safe, and a serverless API on AWS exposes the same decisions to
other systems.

The same idea applies to real cloud fleets: batch and non-urgent jobs can shift in time to cut both
**carbon** and **cost**, as long as backlog and latency stay under control.

## Architecture

```mermaid
flowchart LR
    subgraph Local["Simulation and dashboard (Python)"]
        W[Open-Meteo archive API] --> D[Streamlit dashboard]
        E[Gymnasium environment<br/>energy, workload, battery] --> T[PPO training<br/>Stable-Baselines3]
        T --> M[(Trained policy)]
        M --> D
    end

    subgraph AWS["AWS (Terraform)"]
        C[Client] --> G[API Gateway HTTP API<br/>throttled]
        G --> L[Lambda python3.12 arm64<br/>forecast / weather / allocate]
        L --> CW[CloudWatch logs + error alarm]
        L --> W2[Open-Meteo API]
        B[AWS Budget alert] -.-> L
    end
```

| Action | When the policy chooses it |
|---|---|
| **Boost** - process the whole queue | plenty of renewable energy, or the backlog is critical |
| **Eco** - process only what renewables and battery can power | moderate renewable supply |
| **Defer** - hold non-urgent work | grid is carbon-heavy and renewables are low |

## Repository layout

```
simulation/          Gymnasium environment: energy, workload, battery, reward
training.py          trains the PPO agent -> models/ppo_datacenter.zip
app.py               Streamlit dashboard (live weather, daily eco-audit, decisions per hour)
lambda/handler.py    dependency-free API: forecast, weather, allocate
infra/terraform/     Lambda, HTTP API, least-privilege IAM, logs, alarm, budget
tests/               pytest suite for the simulator and the API contract
.github/workflows/   CI: ruff, pytest, terraform fmt + validate
```

## Run locally

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python training.py          # optional: retrain the agent
streamlit run app.py
pytest -q                   # 26 tests
```

## Deploy the API (Terraform)

```bash
cd infra/terraform
terraform init
terraform apply -var budget_email=you@example.com
curl "$(terraform output -raw api_url)/schedule?mode=forecast&hour=14"
curl -X POST "$(terraform output -raw api_url)/schedule" -d '{"mode":"allocate","carbon":620,"solar":10}'
```

`terraform destroy` removes everything. At low traffic the stack stays inside the AWS free tier.

## Design decisions

- **Guardrails over the learned policy.** The PPO agent is fast but can make unsafe choices in rare states.
  Simple rules (for example: never defer when the queue is about to overflow) are applied after it, so the
  system degrades to predictable behaviour.
- **Dependency-free Lambda.** Standard library only: the package is a few KB, cold starts stay short, and
  there is no vendored `numpy` to break between Windows and Linux builds.
- **Input validation and clear errors.** Bad input returns `400`, an upstream weather outage returns `502`,
  and unexpected errors return `500` with details only in CloudWatch.
- **Cost and abuse limits as code.** Reserved concurrency, API throttling, 14-day log retention and a
  tagged monthly budget are all Terraform variables.
- **Least privilege.** The Lambda role can only write to its own log group.

## Roadmap

- [ ] Rebalance the simulator so demand can exceed renewable supply (today the farms always cover the load,
      so every policy shows near-zero grid use), then publish policy benchmarks
- [ ] Serve the trained policy from the Lambda (ONNX export) instead of rules only
- [ ] Use real grid carbon-intensity data instead of the modelled curve
- [ ] Remote Terraform state (S3 with locking) and a deploy job with GitHub OIDC
