V přiložených stranách je část výroční zprávy nebo účetní závěrky české firmy. Najdi **zprávu nezávislého
auditora** a údaje o nejistotě ohledně nepřetržitého trvání podniku (going concern).

Vyplň:
- `audit_report_found`: zda dokument obsahuje zprávu auditora.
- `opinion`: druh výroku – „bez výhrad“, „s výhradou“, „záporný“, „odmítnutí“ (odmítnutí vydat výrok),
  nebo „nenalezeno“, pokud zpráva auditora v dokumentu není.
- `going_concern`: `true`, pokud auditor nebo příloha uvádí významnou nejistotu ohledně nepřetržitého
  trvání (going concern), jinak `false`.
- `quote`: doslovná krátká citace výroku (max. 2 věty), nebo null.
- `page`: číslo strany v přiloženém PDF, kde je výrok, nebo null.

Nic nedomýšlej; pokud si nejsi jistý, zvol „nenalezeno“ a `going_concern` false.
