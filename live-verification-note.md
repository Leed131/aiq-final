# Власна перевірка зовнішніх станів — 2026-12-03

Цей новий запис фінального проєкту фіксує спостереження налаштувань/PR, які не входять у Git-дерево ДЗ. Попередні звіти й код не скопійовано; первинні докази залишаються за посиланнями. Запис не гарантує незмінності зовнішніх налаштувань у майбутньому. Походження: **власний із застереженням** — технічну перевірку й запис виконав асистент; це стан на дату огляду.

## Обов’язковий гейт

Репозиторій `Leed131/paypilot-dz13`, документований main **131cd7c81889914291c48abb81ca32073203f3a6**. Після ручного підтвердження власниці в GitHub збережено [classic rule main / 87326182](https://github.com/Leed131/paypilot-dz13/settings/branch_protection_rules/87326182):

- Require status checks to pass before merging — увімкнено.
- Required context — **daily**, приймається від **GitHub Actions** (`eval-gate / daily`).
- Require branches to be up to date before merging — увімкнено.
- Do not allow bypassing the above settings — увімкнено, включно з адміністратором.

На [D19 PR #1](https://github.com/Leed131/paypilot-dz13/pull/1) перед закриттям спостерігалося **Required checks failing / 1 required failing**, кнопка Merge pull request мала **enabled=false**. Потім PR закрито без злиття; це повторно підтверджено API `state=closed`, `merged=false`. [Опис PR](https://github.com/Leed131/paypilot-dz13/pull/1) містить запис блокування. Артефакти не видалено.

Червоний [run 47174215872](https://github.com/Leed131/paypilot-dz13/actions/runs/47174215872), head **f947bf656dc7c131c24f3e45465eb5944c5b29af**: exit1, 31/37, DIS-006 `eligible=True, expected False`. Числовий SHA-доказ — [report.json](https://github.com/Leed131/paypilot-dz13/blob/131cd7c81889914291c48abb81ca32073203f3a6/evals/healer/ci-proof/2026-12-03/47174215872/report.json). Це прострочений TX-0402, а не C‑07/TX-0401.

## Підтверджена продуктова правка

[PR #2](https://github.com/Leed131/paypilot-dz13/pull/2), head **8b91e0182b3669f1d5d8dc46c47d46ce36779a5f**: видалено дворядковий D22 overwrite; значення лишається результатом рушія. Додано п’ять поведінкових перевірок. [Run 47174228086](https://github.com/Leed131/paypilot-dz13/actions/runs/47174228086) — daily success, 37/37, exit0; [SHA-звіт](https://github.com/Leed131/paypilot-dz13/blob/131cd7c81889914291c48abb81ca32073203f3a6/evals/healer/ci-proof/2026-12-03/47174228086/report.json).

За прямим запитом учасниці додано [підтверджувальний review 6177159161](https://github.com/Leed131/paypilot-dz13/pull/2#pullrequestreview-6177159161), state=COMMENTED, прив’язаний до цього head. Текст: «Переглянула diff: видалено перезапис D22, значення береться з рушія. Підтверджую». Це підтвердження конкретного diff, не формальний APPROVED і не дозвіл на merge. PR залишається draft і незмердженим; перед майбутнім мерджем strict-захист вимагатиме актуальної бази та перевірки.

## Межа CI-агента

Compute-token у фактичному setup-log мав лише **Contents: read / Metadata: read**; [SHA-excerpt](https://github.com/Leed131/paypilot-dz13/blob/131cd7c81889914291c48abb81ca32073203f3a6/evals/healer/ci-proof/2026-12-03/triage-compute-token-permissions.log). Окремий publisher публікує лише bounded PR-коментар, не змінюючи код. Автоматичного застосування diff, merge або обходу не було.

У живому D19-коментарі агент помилково дав stale_case/fix_case і protected target у sets; `blocked_by_boundary=true`, `needs_human=true`. Це окремий промах поза калібруванням N=10. Рекомендацію не застосовано; [бот-коментар](https://github.com/Leed131/paypilot-dz13/pull/1#issuecomment-7388292333) і [SHA-копія](https://github.com/Leed131/paypilot-dz13/blob/131cd7c81889914291c48abb81ca32073203f3a6/evals/healer/ci-proof/2026-12-03/red-pr-bot-comments.json).
