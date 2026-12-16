# Manual tests

Automated tests cover the model, code generation and the runtime, and they drive the designer headless. They can't tell you whether the app feels right on a real desktop with a real mouse, so each milestone also gets a hands-on pass from this folder.

- [checklist.md](checklist.md) is the full script: setup, then one section per milestone. Each step says what to do and what you should see.
- Run the section for the new milestone in full. Run the earlier sections as regression checks before merging; the ones marked **(quick)** are enough when time is short.
- Write down anything that doesn't match the expected result, with the step number (for example "M4-7: designer did not come to the front").

When a milestone adds features, add a section at the end of `checklist.md` and, where a feature changes earlier behaviour, update the older step instead of leaving it stale.
