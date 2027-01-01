# Oracle Cloud Always Free Deployment Guide — K.I.S.A.N. AI

Deploys K.I.S.A.N. AI 24/7 with **zero sleep**, persistent storage, SQLite mandi indexing, and automatic HTTPS via Caddy.

---

## 1. Create the Always Free VM
1. Sign up at Oracle Cloud (`cloud.oracle.com`) and choose your home region (card required for verification only; Always Free stays \$0).
2. **Compute → Instances → Create Instance**:
   - **Image:** Ubuntu 22.04 or 24.04 Minimal
   - **Shape:** `VM.Standard.A1.Flex` (Ampere ARM, Always Free: up to **4 OCPU / 24 GB RAM**; starting with **2 OCPU / 12 GB RAM** is plenty and often easier to allocate)
   - **Boot Volume:** 50–100 GB (Always Free includes 200 GB total)
   - **SSH Keys:** Download your private key (`oracle_kisan.key`)
3. Note your VM's **Public IP** (e.g. `129.154.xx.xx`).

---

## 2. Open Ports 80 & 443 (Two Places on Oracle Cloud!)

### A. VCN Security List
1. Instance → **Subnet** → **Security List** → **Add Ingress Rules**:
   - Source CIDR: `0.0.0.0/0`, Protocol: `TCP`, Destination Port Range: `80`
   - Source CIDR: `0.0.0.0/0`, Protocol: `TCP`, Destination Port Range: `443`

### B. Ubuntu `iptables` Firewall (Inside VM via SSH)
```bash
ssh -i oracle_kisan.key ubuntu@<PUBLIC_IP>

sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
sudo netfilter-persistent save
```

---

## 3. Install Docker & Clone the Repo
```bash
curl -fsSL https://get.docker.com | sh
sudo usermod -aG docker ubuntu
newgrp docker

git clone https://github.com/vedsongire/KISAN_AI.git
cd KISAN_AI
mkdir -p data models config
```

---

## 4. Upload `data/mandi.db` and `models/` from Your PC

On your **Windows PowerShell** (run in `d:\Projects ALL\AI_SEM_5_PROJECT`):
```powershell
# Upload compact indexed SQLite database (no need to upload 2.47 GB CSVs!)
scp -i oracle_kisan.key data\mandi.db ubuntu@<PUBLIC_IP>:~/KISAN_AI/data/
scp -i oracle_kisan.key data\mandi_historical_fallback.csv ubuntu@<PUBLIC_IP>:~/KISAN_AI/data/
scp -i oracle_kisan.key data\district_rainfall_realtime.json ubuntu@<PUBLIC_IP>:~/KISAN_AI/data/

# Upload trained ML model artifacts (6.34 MB)
scp -i oracle_kisan.key models\*.joblib ubuntu@<PUBLIC_IP>:~/KISAN_AI/models/
```
*(Optional: if you don't use Twilio or `data.gov.in`, you don't need to upload any `.env` file at all — Open-Meteo, Nominatim, OSRM, GoodReturns, gTTS, and SQLite work without API keys.)*

---

## 5. Launch with Automatic HTTPS (Caddy)

SSH back into the VM and run:
```bash
cd ~/KISAN_AI

# Free instant HTTPS hostname using your VM IP (or replace with your own domain):
export KISAN_DOMAIN="<PUBLIC_IP>.nip.io"

docker compose -f deploy/oracle/docker-compose.prod.yml up -d --build
```

Check status & logs:
```bash
docker compose -f deploy/oracle/docker-compose.prod.yml ps
docker compose -f deploy/oracle/docker-compose.prod.yml logs -f kisan-ai
```

Verify readiness:
```bash
curl -fsS https://<PUBLIC_IP>.nip.io/health
```
Expected:
```json
{"agents_initialized":true,"fallback_data_available":true,"models_loaded":true,"sqlite_db_available":true,"status":"ok","voice_agent_ready":true}
```

---

## 6. Updating Later (Zero-Pain Redeploy)
```bash
cd ~/KISAN_AI
git pull origin main
docker compose -f deploy/oracle/docker-compose.prod.yml up -d --build
```

## Notes
- `kisan-ai` runs as non-root `appuser` with `no-new-privileges:true` and is **only** exposed internally to Caddy.
- Only ports `80` and `443` (plus SSH `22`) are open to the public internet.
- Verified Nominatim coordinates are cached permanently in `data/mandi.db` (`mandi_coords` table) so requests stay fast and avoid IP rate bans.
