# Optional authenticator two-factor authentication

Audarr can ask for an authenticator code after your username and password. This
protects the instance owner's login; it does not create separate user accounts.
It is off by default. No Google account, Google Cloud registration or subscription
is required. Use HTTPS when accessing Audarr across an untrusted network.

## Turn it on

1. Open **Settings → General → Security**. Save a username and password and choose
   **Login page** authentication if you have not already.
2. Choose **Set up authenticator** and confirm your current Audarr password.
3. In your authenticator app, add an account and scan the QR code. Google
   Authenticator, Microsoft Authenticator, Aegis and other TOTP apps work. If you
   are on the same phone or cannot scan, expand the manual setup key instead.
4. Enter the app's six-digit code and select **Verify & enable**. Setup expires
   after ten minutes and does not turn on 2FA until a code is verified.
5. Copy or download the ten recovery codes, store them somewhere private outside
   Audarr, and confirm that you saved them. They are shown only once.

Enabling 2FA requires sign-in on **all networks**, including your LAN, and ends
other existing browser sessions. Your current browser stays signed in. Login
method, username and password changes require turning 2FA off first and enrolling
again afterward.

## Sign in and recover access

Enter your usual username and password, then the authenticator code. Each code
can be used only once. If you just used a code, wait for the next one. Audarr
accepts a small clock difference; keep the server and phone clocks correct.

If your phone is unavailable, select **Use a recovery code** on the verification
screen. Each recovery code works once and still requires your password. The
settings panel shows how many remain. **Replace recovery codes** generates ten
new codes and invalidates the previous set; it requires your password and an
authenticator or unused recovery code.

**Turn off 2FA** also requires your password and a current authenticator or unused
recovery code. Password sign-in stays enabled on all networks afterward.

## Integrations and backups

Home Assistant, scripts and other API-key integrations keep working. API keys are
powerful credentials and do not require an authenticator code. Never publish them.

QR images are generated locally by Audarr, with no third-party QR service. The
authenticator secret is encrypted in the server configuration using a key derived
from its session secret; recovery codes are stored as keyed hashes. Anyone with
access to the full configuration or a backup must be treated as an administrator.
Keep backups private: they include the information needed to restore 2FA. Restoring
an older backup can restore previously used recovery codes and older settings.
