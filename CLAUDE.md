# CLAUDE.md

@AGENTS.md

## Claude Code notes

- The maintainer mainly writes Dart and Kotlin. Python is used here only because
  skill scripts must run in Claude's sandbox with no extra installs; keep the
  Python plain and well commented.
- When editing `skills/personal-tutor/SKILL.md`, remember it is read by Claude at runtime:
  write instructions to the model, keep the frontmatter `description` specific
  about when to use the skill, and keep the body under ~500 lines.
- Verify CLI changes against the fixture build before committing:
  `python3 -m unittest discover -s tests`.
