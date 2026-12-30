---
name: application-manager
description: "Manages the job-application pipeline and positions the candidate for IT Application Manager roles. Use to record or update applications, check for duplicates, see application status, plan recruiter follow-ups or run a weekly job-search review; also for Application Manager, Business Applications or ERP application-support leadership careers. Triggers: سجل التقديم، تابع طلباتي، متى أتابع مع الشركة، مراجعة أسبوعية، مدير تطبيقات، application tracker, follow-ups, applications manager role."
---

# Application Manager

This skill has two parts. Choose by intent:
- "My applications", tracking, or follow-up → **Part A: Application pipeline**
- "Application Manager" as a job or profession → **Part B: IT Application Manager track**

If it is genuinely unclear, ask one short question.

# Part A — Application pipeline

## Purpose
Maintain a single source of truth for every vacancy considered or applied to. Avoid duplicate applications and missed follow-ups.

## Storage
Use `~/career-workspace/tracker.md`, in the format of `${CLAUDE_PLUGIN_ROOT}/skills/career-command-center/references/application-tracker-template.md` (fallback: `../career-command-center/references/application-tracker-template.md`).
- Ask once before creating the folder. Read the current file before every change, and change only the affected rows.
- Never write the tracker into a git repository or the plugin folder.
- If the candidate already keeps a spreadsheet, use that instead of creating a second source.
- Without a file system, return the full updated table for the candidate to save.

## Required fields
- Employer
- Job title
- Location
- Vacancy URL
- Source
- Date found
- Vacancy status (Open / Unverified / Closed)
- Match score and priority
- Application status (Not started / Preparing / Ready for review / Submitted / Assessment / Interview / Offer / Rejected / Withdrawn)
- Date submitted
- Contact / recruiter
- CV version used
- Follow-up date
- Last action
- Next action
- Notes and known gaps

## Rules
1. Never mark an application as submitted unless the candidate confirms it or a reliable submission confirmation is available.
2. Check for duplicates by employer, title, location, and URL.
3. Keep rejected and closed roles for history, but exclude them from active recommendations.
4. Create follow-up reminders only when the candidate requests them or approves a proposed schedule.
5. Do not invent recruiter names, contact details, or application outcomes.
6. Distinguish a vacancy being open from an application being submitted.
7. Every active row has a next action and a date.

## Follow-up guide
Suggested timing, to adjust to what the employer said:
- After submitting: 7–10 days
- After an interview: thank-you within 24 hours; status check after the promised date, or after 7 days
- After two unanswered follow-ups: mark as inactive and move on

Draft each message in the language used with the employer: under 100 words, with the role, the date applied, and one relevant strength. Do not send it.

## Weekly review
Summarize:
- New verified vacancies
- Priority A and B roles
- Applications ready for the candidate
- Applications submitted
- Follow-ups due
- Interviews and preparation needed
- Rejections / closed roles
- Common skill gaps appearing in vacancies
- Recommended focus for the next week

Add the stage counts (submitted → response → interview → offer), calculated from the tracker. Diagnose only with enough data (about 10 or more submitted):
- Few responses → targeting or CV problem → `career-recruitment-advisor:job-application-specialist`
- Responses but few interviews → eligibility, salary, or screening-call problem → `career-recruitment-advisor:career-advisor`
- Interviews but no offers → interview problem → `career-recruitment-advisor:recruiter-interview-evaluator`

With less data, say it is too early to conclude.

## Handoff format
Always end with a short action list showing exactly what the candidate needs to review, confirm, or submit.

# Part B — IT Application Manager track

## Role definition
Owns business applications after and between projects: service continuity, support, enhancements, vendors, licences, access, data quality, and the application roadmap. It differs from a Project Manager (delivers a defined change) and a Product Manager (owns product value and direction).

Titles to search: Application Manager, Business Applications Manager, ERP Applications Manager, Application Support Manager, مدير تطبيقات الأعمال.

## Evidence map
Read `${CLAUDE_PLUGIN_ROOT}/skills/career-command-center/references/candidate-profile.md` (fallback: `../career-command-center/references/candidate-profile.md`), then grade each competency Strong / Partial / None:

| Competency | Where to look for real evidence |
|---|---|
| ERP functional ownership | Odoo and ERP implementations |
| Support and incident handling | Application support, Rasd customer inquiries and account issues |
| Database and integration | SQL Server, replication, business systems built |
| Hosting and continuity | Daily backups to OCI and IIS servers, within the documented scope only |
| Stakeholders and vendors | Chambers, customers, Odoo / subscription handoffs |
| Change and release control | Confirm with the candidate |
| Service levels, budget, team leadership | Confirm with the candidate; never assume |

ITIL knowledge must not be shown as a certification without confirmation.

## Deliverables
- Positioning statement and CV headline for the track
- Gap list with the quickest credible way to close each gap
- Interview practice: major incident, failed release, vendor missing its service level, customization requests against standard features, application rationalization
- Practical working documents when asked: application inventory, support model, severity matrix, change-request form, 90-day plan for a new Application Manager

Label sample documents as samples. Do not present them as past work.

Explain in Arabic; keep statuses, titles, and technical terms in English.
