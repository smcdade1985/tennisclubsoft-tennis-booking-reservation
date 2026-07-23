"""
Copy this file to partners_config.py and fill in your real member ID, name,
notification email, and partner roster. partners_config.py is gitignored —
never commit it, since it identifies you and your playing partners by name,
member ID, and personal email.
"""

YOUR_MEMBER_ID = "your-member-id"
YOUR_NAME      = "Your Name"
GMAIL_ADDRESS  = "your-notification-email@example.com"

# Registered partners (member id + name + email for the calendar invite).
# Add one entry per partner you might book with; select which one to use
# for a given run with --partner (defaults to DEFAULT_PARTNER below).
PARTNERS = {
    "example": {"member_id": "partner-member-id", "name": "Partner Name",
                "email": "partner-email@example.com"},
}
DEFAULT_PARTNER = "example"
