# Nginx Deployment Guide for cdoeroom.cloud

This document provides step-by-step instructions to apply Nginx reverse proxy configuration on your Ubuntu Server.

---

## 1. Verify Project Directory and Configuration File
Ensure you are in the project root directory and check that the Nginx configuration file is ready.

```bash
pwd
ls -la deploy/nginx/cdoeroom.cloud.conf
```

---

## 2. Remove Existing Broken Symlink (If any)
Clean up any corrupted or broken symlinks to prevent syntax check blocks:

```bash
sudo rm -f /etc/nginx/sites-enabled/cdoeroom.cloud
```

---

## 3. Copy Configuration File
Copy the configuration template from your project folder to Nginx's `sites-available` directory:

```bash
sudo cp deploy/nginx/cdoeroom.cloud.conf /etc/nginx/sites-available/cdoeroom.cloud
```

---

## 4. Deactivate Default Configuration
Disable Nginx's default site configuration to ensure your custom IP redirection works correctly:

```bash
sudo rm -f /etc/nginx/sites-enabled/default
```

---

## 5. Enable the New Configuration
Create a symbolic link to `sites-enabled` to activate your domain settings:

```bash
sudo ln -sfn /etc/nginx/sites-available/cdoeroom.cloud /etc/nginx/sites-enabled/cdoeroom.cloud
```

---

## 6. Test Nginx Syntax
Always run a syntax test before reload to avoid server crashes:

```bash
sudo nginx -t
```
*Expected Output:*
```text
nginx: the configuration file /etc/nginx/nginx.conf syntax is ok
nginx: configuration file /etc/nginx/nginx.conf test is successful
```

---

## 7. Reload Nginx Service
Apply the configuration updates:

```bash
sudo systemctl reload nginx
```

---

## 8. Verify FastAPI App (Uvicorn Port 8000)

Check if the FastAPI backend service is listening on port `8000`:

```bash
sudo ss -ltnp | grep 8000
```

If port `8000` is **NOT** open, start the app manually from the project root directory:

```bash
source .venv/bin/activate
python -m uvicorn main:app --host 0.0.0.0 --port 8000
```

---

## 9. Verification Tests

### Test Server IP Redirections (retains paths & queries)
Use `curl -I` to verify that Nginx intercepts raw IP requests and forces SSL domain redirections. Replace `YOUR_SERVER_IP` with your actual Ubuntu server IP address.

```bash
# Test root IP access
curl -I http://YOUR_SERVER_IP/

# Test admin path access via IP
curl -I http://YOUR_SERVER_IP/admin

# Test login path access via IP
curl -I http://YOUR_SERVER_IP/login
```

**Expected Location Headers:**
- For `http://YOUR_SERVER_IP/` $\rightarrow$ `Location: https://cdoeroom.cloud/`
- For `http://YOUR_SERVER_IP/admin` $\rightarrow$ `Location: https://cdoeroom.cloud/admin`
- For `http://YOUR_SERVER_IP/login` $\rightarrow$ `Location: https://cdoeroom.cloud/login`

---

### Test Domain-Level Operations
Verify HTTPS status and path normalization redirections (e.g. www subdomain admin routes forward to secure apex domain):

```bash
# Test secure apex admin
curl -I https://cdoeroom.cloud/admin

# Test secure www subdomain
curl -I https://www.cdoeroom.cloud/
```

---

## 10. Troubleshooting

* **`cp: cannot stat` error**: The configuration file `deploy/nginx/cdoeroom.cloud.conf` was not cloned or generated correctly. Ensure you ran the generation hooks and verify file existence using `ls -la deploy/nginx/`.
* **`nginx -t` error pointing to `sites-enabled/cdoeroom.cloud` (Cannot open file)**: This means Nginx is trying to read a broken symbolic link pointing to a deleted path. Run `sudo rm -f /etc/nginx/sites-enabled/cdoeroom.cloud` to clear it and link again.
* **`502 Bad Gateway` error on domain pages**: The reverse proxy is functioning, but the FastAPI backend application is offline. Verify uvicorn state using `sudo ss -ltnp | grep 8000` and start it up if needed.
