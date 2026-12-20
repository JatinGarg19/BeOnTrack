title: Jira Query Language (JQL) basics
topics: jira, jql, search, filters, queries
level: beginner

## The shape of a query
JQL queries are field, operator, value: `project = CONN AND status = Done`. Join clauses with AND or OR, and use parentheses to group them.

## Useful operators
`=` and `!=` compare one value, `IN` and `NOT IN` compare a list (`status IN ("In Progress", Done)`), `~` searches text (`summary ~ "timeout"`), and `IS EMPTY` finds fields with no value. Dates support relative values such as `resolved >= -7d`.

## Your own work
`currentUser()` refers to the person searching, so `assignee = currentUser() AND resolved >= -7d` lists what you resolved in the last week. `ORDER BY resolved DESC` sorts the results.

## Saving filters
Save a query you run often as a filter, and use it on a dashboard or subscribe to it so the results come to you.
