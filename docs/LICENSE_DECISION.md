# License decision

Status: open. The owner decides before the repository goes public. Until a
LICENSE file is added, all rights are reserved by default and others may
not legally reuse the code.

## Options

- **MIT**: shortest and most permissive. Anyone can use, modify, and sell
  the code, keeping the copyright notice. Best for maximum adoption and
  portfolio visibility. No protection against closed commercial forks.
- **Apache 2.0**: permissive like MIT, plus an explicit patent grant and
  contribution terms. Slightly longer. A common choice for agent and
  infrastructure projects that expect company contributors.
- **AGPL 3.0**: strong copyleft. Anyone running a modified version as a
  network service must share their source. Protects against closed hosted
  forks, but reduces adoption by companies.
- **Source available, custom terms**: public code with restricted
  commercial use. Keeps control, but it is not open source and limits
  community contribution.

## Recommendation to decide

If the goal is visibility, learning, and community adoption, MIT or
Apache 2.0. If the goal is a future paid hosted product built on this
code, consider AGPL 3.0 or source available terms, with legal advice
before choosing.

## How to apply the decision

Add the chosen license text as LICENSE in the repository root, update the
License section in README.md, and note the decision date here.
