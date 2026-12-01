"""Identifier capture retained after a newly opened workflow is rewound.

The real rollback restores the prior active workflow and pending question,
but leaves the capture object created by the now-rewound workflow turn.
"""


def build_cases(make_case):
    return [make_case(
        "clause_identifier_capture_after_opening_workflow_rollback",
        "1234567890", "english", "identifier", active=False,
        intents=[{
            "name": "order_verification", "samples": ["Verify my order number"],
            "route": "workflow:wf-x", "entities": ["order_id"],
            "confidence_threshold": .7,
        }],
        identifier_capture={
            "workflow": "wf-x",
            "awaiting": {
                "node": "collect_order", "variable": "order_id",
                "entity": {
                    "name": "order_id", "dataType": "text",
                    "regexPattern": r"(?<![0-9])([0-9]{10})(?![0-9])",
                },
            },
        },
        decision={
            "scope": "out_of_scope", "confidence": .99,
            "next_action": "redirect_to_goal",
        },
        state={"workflow_ever_routed": True},
    )]
