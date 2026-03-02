# NetSentinelAI — Network Baseline & Anomaly Detection (POC)

A SaaS proof-of-concept that ingests network telemetry, learns a traffic baseline
with a TensorFlow Dense Autoencoder, and flags anomalies in real time.
Observability is handled by Prometheus + Elasticsearch + Grafana.

---

## Execution Plan

### Phase 1 — Infrastructure (Terraform)
| Step | Action | Artifact |
|------|--------|----------|
| 1.1 | Define AWS provider, VPC, public subnet, Internet Gateway, route table | `terraform/main.tf` |
| 1.2 | Create Security Groups (SSH 22, HTTP 80/443, Grafana 3000, Prometheus 9090, ES 9200) | `terraform/main.tf` |
| 1.3 | Provision EC2 `t3.medium` with latest Ubuntu 22.04 AMI and an SSH key pair | `terraform/main.tf` |
| 1.4 | Externalise every tuneable into variables with sane defaults | `terraform/variables.tf` |
| 1.5 | Expose instance public IP, VPC ID, and SG ID as outputs | `terraform/outputs.tf` |
| 1.6 | Validate with `terraform init && terraform plan` | — |

### Phase 2 — Configuration & Deployment (Ansible + Docker)
| Step | Action | Artifact |
|------|--------|----------|
| 2.1 | Create dynamic Ansible inventory (populated from Terraform outputs) | `ansible/inventory/hosts.ini` |
| 2.2 | Write playbook: install Docker CE, Docker Compose v2, system hardening | `ansible/playbooks/deploy.yml` |
| 2.3 | Write `docker-compose.yml` (Django app, Prometheus, Elasticsearch, Grafana) | `docker/docker-compose.yml` |
| 2.4 | Configure Prometheus scrape targets for Django `/metrics` endpoint | `docker/prometheus/prometheus.yml` |
| 2.5 | Configure Grafana auto-provisioned datasources (Prometheus + ES) | `docker/grafana/provisioning/` |
| 2.6 | Ansible role to sync project files to EC2 and run `docker compose up -d` | `ansible/roles/app/` |

### Phase 3 — Django Application & ML Pipeline
| Step | Action | Artifact |
|------|--------|----------|
| 3.1 | Scaffold Django project (`netsentinel`) + app (`detector`) | `app/` |
| 3.2 | Build data ingestion API (`POST /api/ingest/`) — accepts JSON network events | `app/detector/views.py` |
| 3.3 | Implement TensorFlow Dense Autoencoder (encoder → bottleneck → decoder) | `app/detector/ml/autoencoder.py` |
| 3.4 | Build training pipeline: read SQLite rows → normalise → fit autoencoder | `app/detector/ml/pipeline.py` |
| 3.5 | Build inference endpoint (`POST /api/predict/`) — returns anomaly score | `app/detector/views.py` |
| 3.6 | Expose Prometheus metrics (ingestion count, anomaly count, latency histogram) | `app/detector/metrics.py` |
| 3.7 | Forward syslog-style events to Elasticsearch | `app/detector/logging.py` |

### Phase 4 — Integration & Smoke Testing
| Step | Action | Artifact |
|------|--------|----------|
| 4.1 | Generate synthetic network traffic (normal + attack patterns) | `scripts/generate_traffic.py` |
| 4.2 | Train the autoencoder on baseline traffic | Management command |
| 4.3 | Push anomalous traffic and verify Grafana alerts fire | Manual / script |
| 4.4 | End-to-end walkthrough and documentation | This README |

---

## Directory Structure

```
NetSentinelAI/
├── terraform/                  # Phase 1 — AWS infrastructure as code
│   ├── main.tf                 # VPC, Subnet, IGW, SG, EC2
│   ├── variables.tf            # Tuneable parameters
│   ├── outputs.tf              # Exported values (IP, IDs)
│   └── terraform.tfvars.example
│
├── ansible/                    # Phase 2 — Server configuration
│   ├── inventory/
│   │   └── hosts.ini
│   ├── playbooks/
│   │   └── deploy.yml
│   └── roles/
│       ├── docker/tasks/main.yml
│       └── app/tasks/main.yml
│
├── app/                        # Phase 3 — Django + ML application
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── manage.py
│   ├── netsentinel/            # Django project
│   │   ├── settings.py
│   │   ├── urls.py
│   │   └── wsgi.py
│   └── anomalies/              # Django app (API + ML)
│       ├── models.py           # NetworkAnomaly model
│       ├── serializers.py      # DRF serializers
│       ├── views.py            # List, detail, summary, timeline
│       ├── filters.py          # django-filter FilterSet
│       ├── urls.py
│       ├── admin.py
│       └── management/commands/ # Future: ML training command
│
├── docker/                     # Phase 2 — Compose & observability configs
│   ├── docker-compose.yml
│   ├── prometheus/
│   │   └── prometheus.yml
│   ├── grafana/provisioning/
│   │   ├── datasources/datasources.yml
│   │   └── dashboards/dashboards.yml
│   └── elasticsearch/
│       └── elasticsearch.yml
│
├── scripts/                    # Phase 4 — Utilities
├── .gitignore
└── README.md
```

---

## Quick Start (after all phases are complete)

```bash
# 1. Provision infrastructure
cd terraform
cp terraform.tfvars.example terraform.tfvars   # fill in your values
terraform init && terraform apply

# 2. Configure and deploy
cd ../ansible
ansible-playbook -i inventory/hosts.ini playbooks/deploy.yml

# 3. Access
# Django app  → http://<EC2_PUBLIC_IP>
# Grafana     → http://<EC2_PUBLIC_IP>:3000  (admin / admin)
# Prometheus  → http://<EC2_PUBLIC_IP>:9090
```

---

## Phase 2 — Running the Ansible Playbook

### Prerequisites

| Tool | Install |
|------|---------|
| Ansible 2.15+ | `pip install ansible` |
| `community.docker` collection | `ansible-galaxy collection install community.docker` |
| `rsync` on local machine | Pre-installed on macOS; `apt install rsync` on Linux |

### Step-by-step

```bash
# 1. Grab the public IP from Terraform
cd terraform
export EC2_IP=$(terraform output -raw instance_public_ip)

# 2. Populate the inventory file
cd ../ansible
sed -i.bak "s/<EC2_PUBLIC_IP>/$EC2_IP/" inventory/hosts.ini
sed -i.bak "s/<YOUR_KEY_NAME>/my-aws-keypair/" inventory/hosts.ini

# 3. Verify connectivity
ansible netsentinel -m ping

# 4. Run the full playbook
ansible-playbook playbooks/deploy.yml

# 5. Verify the stack is running (from your laptop)
curl http://$EC2_IP:8000/      # Django
curl http://$EC2_IP:9090/      # Prometheus
curl http://$EC2_IP:3000/      # Grafana (admin / admin)
```

### What the playbook does

1. **Waits for cloud-init** to finish on the fresh EC2 instance.
2. **Installs Docker CE** from the official Docker repository, plus the Compose v2 plugin.
3. **Adds the `ubuntu` user** to the `docker` group (no sudo needed for containers).
4. **Tunes `vm.max_map_count`** to 262144 (required by Elasticsearch).
5. **Syncs** the `docker/` and `app/` directories to `/opt/netsentinel/` on the remote host.
6. **Launches** `docker compose up -d` with all four services.

### Docker Compose service map

| Service | Image | Port | Purpose |
|---------|-------|------|---------|
| `web` | Built from `app/Dockerfile` | 80, 8000 | Django + ML API |
| `prometheus` | `prom/prometheus:v2.53.0` | 9090 | Metrics collection |
| `elasticsearch` | `elasticsearch:8.14.0` | 9200 | Event / log storage |
| `grafana` | `grafana/grafana:11.1.0` | 3000 | Dashboards |
