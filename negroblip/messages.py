"""Editable text for message dialogs and connection failures. Restart NegroBlip after changing these."""

# Title bar and heading of the popup shown after a failed connection.
ERROR_DIALOG_TITLE = "NegroBlip"
ERROR_DIALOG_HEADING = "Shitty VPN my nigga..."
ERROR_DIALOG_BUTTON = "Close"

# Text shown in the popup. {message} is the failure reason and {attempts} is how many tries were made.
ERROR_DIALOG_BODY = "{message}\n\nGave up after {attempts} attempt(s). Fuck dat hoe."

# Text shown under "Disconnected" in the main window after a failure.
WINDOW_FAILURE_TEXT = "{message}"

# Shorter text for specific failures, used only in the main window. The popup keeps the full text.
WINDOW_FAILURES = {
    "wg_handshake": "Server was gone like ur father. My negro dat hoe is whitelisted asf, bout offline asf, or bout revoked asf. Hoe.",
}

# Text shown in the main window after you cancel a connection attempt.
CANCELLED_TEXT = "Aight, fuck it. Connection attempt cancelled."

# Failure reasons. {value} is filled in with the server or detail for that failure.
FAILURES = {
    "wg_handshake": "WireGuard handshake failed. The server did not respond to this config. i.e., Either the bitchless mf is whitelisting, the server is down, or the config is revoked.",
    "wg_interface": "Dis bitch won't get up. WireGuard interface did not come up.",
    "no_route": "Where da fuck is da road? No network route to WireGuard server {value}.",
    "resolve": "Dat server ghosted yo ass. Could not resolve VPN server {value}.",
    "ovpn_screen": "Server actin' shady asf. OpenVPN server check failed: {value}",
    "ovpn_auth": "Bouncer said hell nah. OpenVPN authentication failed. Check the username and password.",
    "ovpn_cert": "Dat ID look fake asf. OpenVPN could not verify the server certificate.",
    "ovpn_failed": "Dis shit broke. OpenVPN failed to connect. Check the profile and credentials.",
    "ovpn_tls": "Left yo ass on read. OpenVPN TLS negotiation failed. The server did not answer or the keys do not match.",
    "ovpn_timeout": "Slow asf, I'm out. OpenVPN timed out before the tunnel came up.",
    "ovpn_interface": "Tunnel's on strike. OpenVPN tunnel interface is not up.",
    "gateway": "Gateway actin' brand new. The tunnel came up, but its gateway {value} did not respond.",
    "wan": "Ain't no internet in dis bitch. The tunnel came up, but internet access through it failed. Your normal connection was kept.",
}

# Heading for other error popups.
GENERIC_ERROR_HEADING = "Some shit went sideways"

# One-time permission popup.
ACCESS_HEADING = "Lemme in, dammit"
ACCESS_BODY = (
    "NegroBlip needs permission to start and stop VPN connections on this computer. "
    "You'll enter your system password once, and future connections won't ask again. "
    "Quit bein' stingy."
)
ACCESS_NOTE = "You can change this later in Settings."
ACCESS_DENIED = "Got cockblocked. VPN access was not granted.\n{error}"
ACCESS_PARTIAL = "Da hell is dis? VPN access was installed, but this session still requires a password."

# Helper update popup.
UPDATE_BODY = (
    "Yo helper old asf. The latest connection features need an updated VPN helper. "
    "Updating asks for your system password once."
)

# Confirmation popups. {verb} is Connect or Reconnect and {name} is the server.
CONNECT_CONFIRM = "Finna hop on dis hoe? {verb} {name}?"
DISCONNECT_CONFIRM = "You dippin' already? Disconnect {name}?"

# Other popups.
NO_PROFILE = "Connect to what, dumbass? Import and select a profile first."
AUTH_PROMPT = "Gimme yo login. Enter your OpenVPN username and password."
HELPER_FAILED = "Dis bitch choked. The VPN helper failed."

# Config editor and rename popups.
DISCARD_EDITS = "You finna throw dat away? Discard your unsaved changes to this config?"
DELETE_HEADING = "Delete this config?"
DELETE_BODY = "{name} will be removed from NegroBlip along with its IP history and saved options."
DELETE_IN_USE = "{name} is in use. Disconnect from it before deleting it."
RENAME_HEADING = "Gimme a name for dis hoe"

# System check popup.
CHECK_HEADING = "Yo machine actin' up"

# Desktop notifications.
NOTIFICATIONS = {
    "connected": "We in dis bitch. VPN connected",
    "disconnected": "Aight, I'm out. VPN disconnected",
    "blocked": "Ain't shit leavin'. Kill switch active",
}

# Startup loader. One line is picked at random each time the app opens.
SPLASH_SECONDS = 4.5
SPLASH_LINES = [
    "Don't ride a train without a coat homie, network bout exposed asf, let's fix that.",
    "Yo ISP be readin' yo search history like it's the Sunday paper. Nah.",
    "Public Wi-Fi out here actin' like a free sample. Strap in.",
    "Fuelin' up da rocket. Packets bout to go ghost.",
    "Walkin' round with yo IP out like dat? Put some clothes on, homie.",
    "Somebody always watchin' da block. We takin' da back alley.",
    "Encryptin' yo shit so hard even yo mama can't see it.",
    "Hold up, lemme put a mask on dis traffic real quick.",
    "Rocket's warmin' up. Trackers bout to be lost asf.",
    "Ain't nobody snitchin' on these packets today.",
    "We 'bout to blast off past every nosy-ass router on da way.",
    "Yo connection naked as hell. Gimme a sec, I got a jacket.",
]

# Shown when the computer's own internet connection is down.
OFFLINE_HEADING = "Yo Wi-Fi ghosted us"
OFFLINE_BODY = "{detail}\n\nNegroBlip will be ready again once your internet is back."
LINK_LOST = "Your network connection dropped. The VPN can't reach anything until it's back."
TUNNEL_STALL_TITLE = "Poor WAN/NAT health"
TUNNEL_STALL = "VPN's connected but WAN and/or NAT health is poor."
TUNNEL_STALL_BODY = (
    "VPN's connected but WAN and/or NAT health is poor.\n\n"
    "Traffic isn't reaching the internet through this VPN server. Try reconnecting or switching to another server."
)

# WARP status badge and notification.
WARP_FAILED = "WARP couldn't connect. Traffic is staying on your VPN server."
WARP_DROPPED = "WARP dropped. Traffic went back to your VPN server."

# Failures that will not be retried.
NO_RETRY = {"ovpn_auth", "ovpn_cert"}


def failure_text(reason, value="", fallback=""):
    template = FAILURES.get(reason or "")
    if not template:
        return fallback
    return template.replace("{value}", value or "")


if __import__("os").name == "nt":
    ACCESS_BODY = ACCESS_BODY.replace("You'll enter your system password once", "You'll approve administrator access once")
    ACCESS_PARTIAL = ACCESS_PARTIAL.replace("a password", "administrator approval")
    UPDATE_BODY = UPDATE_BODY.replace("your system password", "administrator approval")
