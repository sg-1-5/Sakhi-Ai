# Product requirements

Sakhi AI helps adults track menstrual experiences and understand patterns from their own observations. The research prototype should demonstrate structured agent actions, verifiable records, grounded information and reproducible evaluation. Develop with synthetic data only.

| Capability | Expected behavior |
| --- | --- |
| Cycle tracking | Record and correct period starts and ends. Compute lengths from consecutive observed starts and show history. Surface unusual changes relative to personal history, with unknown status where observations are missing. |
| Symptoms and bleeding | Record pain, cramps, mood, fatigue, other symptoms, self-reported flow, leakage, overflow and menstrual product changes independently. Keep observation windows with counts. |
| Conversation | Resolve relative time using the caller's timezone and ask when ambiguous. For “My period started yesterday,” propose a structured update for confirmation. For “Compare my last three cycles,” read authorized observations and calculate deterministically. |
| Memory | Support recent context, user preferences, retained history and optional semantic recall. Indicate confirmed observations, reported experiences and estimates. Allow correction, export and deletion. |
| Prediction | Estimate next start using personal history, display uncertainty and abstain when data is insufficient. |
| Medical information | Provide sourced general education in context, abstain when support is missing and route possible urgent concerns before routine work. |
| Monitoring and reports | Offer opt-in reminders, missed-entry check-ins, recurring symptom summaries and user-initiated reports of reported history for a clinician. Default to discreet copy. |
| Later experiments | Compare base, RAG and tuned models. Explore English, Hindi and Hinglish, then assess voice consent and accessibility. |

The prototype excludes diagnosis, prescription, contraception and fertility guidance. Missing records must stay unknown. Public release and real-user enrollment require qualified clinical and privacy review.
