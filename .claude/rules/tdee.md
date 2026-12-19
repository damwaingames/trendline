---
paths:
  - "src/trendline/**"
---

## TDEE comes only from logged food and weight
- **Why:** the person's own data is the point of the app. Other apps mix in other things: MacroFactor's trend can include the goal rate, and it revises past values.
- **Instead:** let the model work it out, starting from a formula's guess until there's enough data. Don't add a manual override, and never import or use another app's trend or TDEE.
