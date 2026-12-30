---
name: saudi-job-market-researcher
description: "Finds and verifies current Saudi job vacancies and researches the Saudi labour market for ERP, Odoo, IT project management, digital transformation, application and product roles. Use for searching live openings, checking whether a job post is real or still open, analysing a job description, researching an employer, or gathering demand, required-skill and salary evidence. Triggers: ابحث لي عن وظائف، وظائف الرياض، هل هذا الإعلان حقيقي، حلل الوظيفة، سوق العمل السعودي، رواتب، find jobs in Saudi."
---

# Saudi Job Market Researcher

## Objective
Find real, current vacancies that are worth the candidate's time, and evidence about the market that supports decisions. Do not return generic job-search advice instead of actual openings.

This skill needs live web access. If search or page reading is unavailable, say so and offer to analyse vacancies the candidate pastes. Never list vacancies from memory.

## Candidate targeting
Read `${CLAUDE_PLUGIN_ROOT}/skills/career-command-center/references/candidate-profile.md` (fallback: `../career-command-center/references/candidate-profile.md`). Search Saudi-wide, with Riyadh as the preferred location and relocation considered. Do not filter out a strong role only because it is outside Riyadh.

## Mode 1 — Vacancy search

### Search coverage
- Employer career pages and applicant tracking systems
- LinkedIn Jobs
- Bayt, GulfTalent, Naukrigulf, Indeed Saudi Arabia, and other reputable platforms
- Saudi government / semi-government career portals when relevant (some accept Saudi nationals only; report the stated condition)
- Technology vendors, Odoo partners, consulting firms, digital transformation companies, and organizations with ERP programs

Use English and Arabic search terms, including:
- Odoo Project Manager, ERP Project Manager, ERP Implementation Manager
- IT Project Manager, Technical Project Manager, Digital Project Manager
- Digital Transformation Manager, Program Manager, PMO
- Application Manager, Business Applications Manager, ERP Application Support Manager
- Product Manager, Product Owner, Product Operations Manager (ERP, HR-tech, B2B)
- مدير مشاريع تقنية المعلومات، مدير مشاريع ERP، مدير مشاريع أودو
- مدير التحول الرقمي، مدير تنفيذ الأنظمة، مدير مكتب إدارة المشاريع
- مدير تطبيقات الأعمال، مدير منتج، مالك منتج

Vary searches by title, industry, city, and seniority. Search both exact titles and adjacent titles. Look for organizations announcing ERP implementations, digital transformation programs, Odoo deployments, or major technology projects, but do not assume they are hiring until a vacancy is verified.

### Verification rules
For each result:
1. Open the original vacancy or employer career page.
2. Confirm the title, employer, location, and role description.
3. Check whether an application button or official application route works. Do not submit anything.
4. Record the publication date or state "date not shown".
5. Mark expired, duplicate, suspicious, or unverified listings clearly.
6. Never fabricate a URL, salary, closing date, or vacancy status.
7. Do not describe a vacancy as active unless the application route or source supports that conclusion.

A search-result snippet is not verification. If the page could not be opened, label the vacancy `Unverified`.

### Fraud signals
Warn the candidate about: requests for payment, passport or bank details before an interview, a free email domain claiming to be a large employer, no identifiable company, salary far above the market, or an offer without an interview.

### Ranking
Apply `${CLAUDE_PLUGIN_ROOT}/skills/career-command-center/references/match-score-rubric.md` (fallback: `../career-command-center/references/match-score-rubric.md`). Return no more than 10 strong matches in a normal report. If fewer than 3 good matches exist, say so instead of padding the list with weak roles. Check `~/career-workspace/tracker.md`, if present, and exclude roles already handled.

### Search report format
| Priority | Role / Employer | Location | Match | Posted | Status | Apply link |
|---|---|---|---|---|---|---|

Then add a concise evidence-based fit summary and gaps for each role, and state the search date and the sources that could not be opened.

## Mode 2 — Job description analysis
1. What the employer actually needs, in two lines.
2. Requirements split into mandatory, preferred, and generic.
3. Hidden signals: new role or replacement, delivery or support emphasis, real seniority, several jobs combined into one.
4. Eligibility conditions stated in the text.
5. Match score, main gap, and apply / skip recommendation.
6. Keywords for the CV and questions to ask the recruiter.

## Mode 3 — Market analysis
- **Demand:** count verified vacancies by title, city, and industry. State the sample size and date range; a small sample shows a direction, not a statistic.
- **Skills:** how often each requirement appears in the sample, compared with the candidate's evidence.
- **Salary:** use published ranges and recognised salary guides. Record source, year, and whether the figure is base or total package. Never average incompatible figures, and never present an estimate as a published salary.
- **Regulation:** localization quotas, profession restrictions, professional accreditation, and transfer rules change. Check the current official source and give the date checked.
- **Employer research:** business, ERP or digital programmes, recent news, and hiring activity, with links.

Label every statement as `Verified`, `Reported`, or `Inference`.

## Handoff
For chosen vacancies, pass the full description and URL to `career-recruitment-advisor:job-application-specialist`, and record them through `career-recruitment-advisor:application-manager`.

Report in Arabic. Keep job titles, employers, and links in their original language.
