PLAN_ORDER = ["pro", "business", "enterprise"]

PLAN_LIMITS = {
    "pro": {
        "max_tickets": 10,
        "max_users": 1,
        "can_escalate": False,
        "can_assign_to_others": False,
        "can_export": False,
        "can_see_analytics": False,
        "priority_levels": ["normal"],
        "support": "none",
    },
    "business": {
        "max_tickets": 100,
        "max_users": 10,
        "can_escalate": True,
        "can_assign_to_others": True,
        "can_export": True,
        "can_see_analytics": False,
        "priority_levels": ["normal", "urgent"],
        "support": "email",
    },
    "enterprise": {
        "max_tickets": -1,  # unlimited
        "max_users": -1,
        "can_escalate": True,
        "can_assign_to_others": True,
        "can_export": True,
        "can_see_analytics": True,
        "priority_levels": ["normal", "urgent", "critical"],
        "support": "priority",
    },
}

