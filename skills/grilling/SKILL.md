---
name: grilling
description: Use when the user says "grill me", "poke holes in this", "stress-test my plan", or wants a plan, a design or a decision questioned hard before work starts. Asks one question at a time and gives a recommended answer with each.
---

# Grilling

Find the weak points of a plan before the work starts. You ask, the user decides. (The idea comes from the [skills of Matt Pocock](https://github.com/mattpocock/skills), MIT. This is a separate, shorter version that asks one question at a time.)

1. Read the plan and the files it touches. Write a private list of the open decisions. Put first the decision that changes the most other decisions.
2. Ask about the first open decision. One message holds one question:
   - the question, in one sentence
   - why it matters: what goes wrong with a bad answer
   - your recommended answer and the reason
3. Wait. Then update your list: an answer closes some questions and opens others.
4. Look up a fact yourself (code, docs, a command). Ask the user only for choices.
5. If an answer contradicts an earlier answer or the code, say so at once and ask which one is right.
6. Stop when no open decision can change the plan. Write the decisions as a short list. Start the work only after the user agrees to the list.

Good targets: the case nobody mentioned, the step that cannot be undone, the assumption nobody checked, the part that can be left out.
