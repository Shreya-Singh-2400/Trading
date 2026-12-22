# Static IP for Groww orders (Tailscale exit node)

Groww accepts **orders** sent through the Trading API only from a static public IP registered at
<https://groww.in/trade-api/api-keys>. Without one, Buy / Exit / Place stop-loss fail with
*"No registered IPs found for this user"*. Prices, charts and positions work without it.

This setup gives the laptop a fixed public IP **from any Wi-Fi**: a small cloud server in Mumbai
with a static IP becomes a Tailscale *exit node*, and the laptop sends its internet traffic through it.
The dashboard stays on the laptop; phone access keeps working.

Time: about 30 minutes, once. Cost: AWS Lightsail $5/month plan (public IPv4, static IP included;
new accounts get 3 months free on it). Check the price on the Lightsail pricing page before you start.

---

## 1. Create the server (AWS Lightsail)

1. Sign in at <https://lightsail.aws.amazon.com> (create an AWS account if needed).
2. **Create instance**:
   - Region: **Mumbai (ap-south-1)**
   - Platform: **Linux/Unix**, blueprint: **OS Only → Ubuntu 24.04 LTS**
   - Plan: **Dual-stack / public IPv4, $5** (not "IPv6-only": Groww needs an IPv4 address)
   - Name: `groww-exit`
3. When it's running: **Networking** tab → **Create static IP** → attach it to `groww-exit`.
   Write the IP down (e.g. `13.xxx.xxx.xxx`). **This is the IP you register with Groww.**

## 2. Make it a Tailscale exit node

In Lightsail, open the instance → **Connect using SSH** (browser terminal). Paste:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
echo 'net.ipv4.ip_forward = 1' | sudo tee -a /etc/sysctl.d/99-tailscale.conf
echo 'net.ipv6.conf.all.forwarding = 1' | sudo tee -a /etc/sysctl.d/99-tailscale.conf
sudo sysctl -p /etc/sysctl.d/99-tailscale.conf
sudo tailscale up --advertise-exit-node
```

The last command prints a login link: open it and sign in with the **same Tailscale account** as
your laptop and phone.

Then in the Tailscale admin console (<https://login.tailscale.com/admin/machines>):
1. Find `groww-exit` → **⋯** → **Edit route settings** → tick **Use as exit node** → Save.
2. **⋯** → **Disable key expiry** (so it doesn't drop off in a few months).

## 3. Use it on the laptop

1. Tailscale icon in the Windows taskbar → **Exit node** → **groww-exit**.
2. Tick **Allow local network access** (keeps your printer / router reachable).
3. Check: open a browser, search **what is my ip**. It must show the Lightsail static IP.

Leave it on. It stays selected after restarts; nothing to do before each trade.
If the server is ever down and the laptop has no internet: Exit node → **None**, and trade in the
Groww app until it's back.

## 4. Register the IP at Groww

1. <https://groww.in/trade-api/api-keys> → **Add static IP**.
2. Primary static IP: the Lightsail static IP. Update.
3. Restart the dashboard, then test with something small (e.g. place a stop-loss on a position
   and cancel it, or buy 1 lot of something you meant to buy anyway).

Brokers usually allow changing the registered IP only about once a week, so get the IP right first.

## Phone

Nothing changes on the phone. It opens the dashboard as before; when you press Exit / Buy /
Stop-loss, the **laptop** sends the order through the exit node. The laptop must be on with the
dashboard running (as today).
