title: Business rules and rules engines: core concepts
topics: rules, rule engine, business rules, conditions, actions, policy, decision tables
level: beginner

## What a rule is
A business rule is a condition and an action: when the condition is true, the action runs. For example, "when a badge has not been used for 90 days, flag it for review." Rules separate decisions that change often from the code that runs them.

## Conditions and actions
Conditions test facts about the data, such as values, dates or membership of a group, combined with AND, OR and NOT. Actions change something or produce a result: set a status, raise an alert, create a task or send a notification. Keep each rule small enough to explain in one sentence.

## Order and conflicts
When two rules match the same data, the engine needs a way to decide: a priority on each rule, the first match wins, or all matches run. Conflicts are a common source of bugs, so write down which rule should win and test that case.

## Decision tables
A decision table lists conditions as columns and outcomes as rows. It is an easy way to review many related rules at once and to spot gaps (combinations no rule covers) and overlaps (combinations two rules cover).

## Testing rules
For each rule, test one case where it should fire, one where it should not, and the edge values (exactly 90 days, 89 and 91). Keep these tests with the rules so a change is checked before it goes live.

## Versioning and review
Treat rules like code: keep a history of changes, who made them and why, and have changes reviewed before they take effect. Being able to roll back a rule is as important as writing it.

## Learning a specific product's rules
Product rule engines add their own rule types, syntax and screens. Learn them from the product's approved documentation and training, and practise in a test environment, never on production data.
