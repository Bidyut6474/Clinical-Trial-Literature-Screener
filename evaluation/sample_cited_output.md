# Sample Cited Output — Example 1 (Synthetic Dataset Only)

**Research Question:** *"What do the eligible synthetic trials report about metformin and cardiovascular outcomes?"*  
**Data Source:** `synthetic` (`backend/data/synthetic_clinical_abstracts.json`, 8 records indexed)  
**Final Workflow Status:** `approved_for_human_review`

## Eligibility Decisions

- **Included (3):**
  - `SYN001` — Composite of cardiovascular death, myocardial infarction, and stroke (`12/120` metformin vs `20/120` placebo)
  - `SYN002` — Composite of cardiovascular death, myocardial infarction, and stroke (`24/160` metformin vs `16/160` placebo)
  - `SYN008` — Myocardial infarction or stroke (`6/80` metformin vs `7/80` placebo)
- **Excluded (4):**
  - `SYN004` — Publication year must be 2015 or later
  - `SYN005` — Human study required; animal or non-human evidence
  - `SYN006` — Total sample size must be greater than 50
  - `SYN007` — Randomized human study required; study is non-randomized
- **Needs Review (1):**
  - `SYN003` — Missing `total sample size` (excluded from synthesis)

## Cited Plain-Language Summary

> Three synthetic randomized, placebo-controlled trials evaluated metformin in adults with type 2 diabetes, reporting cardiovascular outcomes without confidence intervals or p-values [SYN001, SYN002, SYN008]. SYN001 reported a composite of cardiovascular death, myocardial infarction, and stroke in 12 of 120 metformin participants and 20 of 120 placebo participants [SYN001]. SYN002 reported the same composite outcome in 24 of 160 metformin participants and 16 of 160 placebo participants [SYN002]. SYN008 reported myocardial infarction or stroke, distinct from the composite outcomes in SYN001 and SYN002, in 6 of 80 metformin participants and 7 of 80 placebo participants [SYN008].

## Limitations Disclosed

- No confidence interval or p value is reported in the abstracts for SYN001, SYN002, or SYN008 [SYN001, SYN002, SYN008].
- Baseline cardiovascular risk and treatment adherence are not described in SYN001 [SYN001].
- The abstract for SYN002 does not describe baseline cardiovascular risk [SYN002].
- Findings from the SYN002 abstract alone do not establish the cause of the difference [SYN002].
