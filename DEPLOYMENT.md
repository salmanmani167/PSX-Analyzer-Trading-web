# PSX Analyzer - VPS Deployment Guide

## 1. Upload files to VPS
```bash
# Upload all files to your VPS
scp -r * getcounts@your-server-ip:~/www/ai.psx.getcounts.com/
```

## 2. Install Python packages
```bash
cd ~/www/ai.psx.getcounts.com
python3 -m pip install --user -r requirements.txt
```

## 3. Create log directories (need sudo/root)
```bash
sudo mkdir -p /var/log/gunicorn
sudo mkdir -p /var/run/gunicorn
sudo chown getcounts:www-data /var/log/gunicorn
sudo chown getcounts:www-data /var/run/gunicorn
```

## 4. Setup systemd service (need sudo/root)
```bash
sudo cp psx-analyzer.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable psx-analyzer
sudo systemctl start psx-analyzer
sudo systemctl status psx-analyzer
```

## 5. Configure Nginx (need sudo/root)
```bash
sudo cp nginx-config.conf /etc/nginx/sites-available/psx-analyzer
sudo ln -s /etc/nginx/sites-available/psx-analyzer /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx
```

## 6. Setup SSL with Let's Encrypt (optional but recommended)
```bash
sudo apt install certbot python3-certbot-nginx
sudo certbot --nginx -d ai.psx.getcounts.com
```

## Common Commands
```bash
# Check service status
sudo systemctl status psx-analyzer

# Restart service
sudo systemctl restart psx-analyzer

# View logs
sudo tail -f /var/log/gunicorn/psx-error.log

# Stop service
sudo systemctl stop psx-analyzer
```

## Alternative: Run without systemd (quick test)
```bash
cd ~/www/ai.psx.getcounts.com
gunicorn -w 4 -b 127.0.0.1:5000 wsgi:app
```
