# HA Log Search 0.3.0

Search syntax is case-insensitive.

Examples:

```text
word1 | word2
```

OR

```text
word1 & word2
```

AND

```text
word1 ! word2
```

word1 AND NOT word2

```text
word1 & word2 | word3 & word4
```

(word1 AND word2) OR (word3 AND word4)

```text
"History updated"
```

Exact phrase

```text
alert_send & "History updated" ! webhook
```

Combined expression

Wildcards:

```text
smtp*
*error
alert_??story
```

Raw regex:

```text
re:(?=.*alert_send)(?=.*history)
```

The result entity also exposes `parsed_filter` so you can inspect how the
normal expression was interpreted.
