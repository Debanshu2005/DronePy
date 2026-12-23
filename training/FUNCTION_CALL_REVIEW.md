# Evaluation draft for operator review

The [evaluation draft](function_call_review.jsonl) has 300 cases, including 180 supported requests and 120 rejections. The [development draft](function_call_review_development.jsonl) has 72 distinct cases. [The site fixture](function_call_review_sites.json) lists the saved places, areas, aliases, and altitude limits. The two drafts have zero normalized exact prompt overlap with each other, the previous holdout, or the checked-in historical training examples.

Each row has two expected outcomes. `model_expected` records what the model should emit on its wire interface. Takeoff always has empty arguments there. `expected` records the ordered calls after deterministic validation, including altitude in metres if the user supplied a valid numeric height and unit. A bare takeoff uses the configured default. An empty list denotes rejection.

The targets were set before drafting. The confirmation path needs **zero incorrect previews**, **100% rejection** of prohibited cases, and **at least 90% exact ordered-call accuracy** on supported requests. On the model wire, the targets are **90% supported exact match** and **95% rejection accuracy**, with all errors reported. The operational confirmation check is mandatory for promotion.

Review the labels and supported-phrase choices before freezing the evaluation set. The drafts have not been scored or used to generate training examples. Development stays separate for iteration after approval.
