# Construction project costing for Odoo 17

An Odoo 17 Community module for the parts of a construction and real-estate business that the standard apps don't cover: a bill of quantities per project, material requisitions with a two-step approval, budget against actual cost, and unit bookings with instalment schedules and overdue tracking.

This is a demo module, built to show how I would approach these workflows in Odoo. It is not client work and has not run inside a company. It installs and runs on a stock Odoo 17 Community in Docker, its tests run in CI on every push, and everything in the demo data (companies, people, projects, rates) is made up.

![A project's bill of quantities with budget, actual and variance per line; line 1.1 is over budget](docs/images/project-boq.jpg)

## What's in it

| Part | What it does | Code |
|---|---|---|
| Projects | Client, site, project manager, site engineers, site team, dates and status. Budget, actual, variance and % used are computed from the BOQ. | `models/project.py` |
| Bill of quantities | Item number, description, category (civil, structural, finishing, MEP, external), unit, quantity and rate. Actual cost per line comes from approved requisitions. | `models/boq_line.py` |
| Material requisitions | Raised against BOQ lines, approved by a site engineer and then the project manager. Activities go to the next approver; the history keeps who approved what and when. | `models/requisition.py` |
| Budget vs actual | A database view with one budget row and one actual row per BOQ line: a side-by-side bar chart, and a pivot with budget, actual and variance by project and category. | `models/budget_report.py` |
| Property units | Apartments, shops, offices and plots per project, with area, price and status (available, booked, sold). | `models/property_unit.py` |
| Bookings and instalments | A down payment and N monthly or quarterly instalments, generated on confirmation. A daily scheduled job marks late ones overdue and gives the salesperson a follow-up activity. | `models/property_booking.py` |

## The approval rules

A requisition moves from draft, to waiting for the site engineer, to waiting for the project manager, to approved (or rejected with a reason, then back to draft). These rules are enforced in Python, not only by hiding buttons, because any button can be called through RPC:

- The first approval has to come from a site engineer assigned to that project, the second from that project's manager. An engineer or manager on another project gets an access error, and can't see the requisition in the first place.
- Nobody approves a requisition they raised, and the two approvals have to come from two different people, even when the manager is also listed as an engineer.
- The status and approver fields can't be written directly. Only the approval methods change them, after their own checks, so `write({"state": "approved"})` from a client fails.
- Lines are frozen once a requisition is submitted, so the amount that was approved is the amount that counts as actual cost. Approved requisitions can't be deleted.
- If approving would take a BOQ line over budget, the form shows a warning. The manager can still approve (sites run over), and the overrun is written into the history.

![A requisition after the site engineer's approval, waiting for the project manager](docs/images/requisition-engineer-approved.jpg)

![Its history: who approved, the status change, and the activity now waiting for the project manager](docs/images/requisition-chatter.jpg)

## Budget vs actual

![Budget and actual side by side per project](docs/images/budget-graph.jpg)

![Budget, actual and variance by project and category](docs/images/budget-pivot.jpg)

The report is a SQL view rather than stored rows, so it is always current. It has two shapes in one view: `kind` (budget or actual) for the graph, and separate budget, actual and variance measures for the pivot. Grouping a pivot by `kind` gives a Total column that adds budget to actual, which is why the pivot doesn't do that.

## Bookings, instalments and recovery

![A booking with three overdue instalments](docs/images/booking-instalments.jpg)

Confirming a booking books the unit and creates the schedule: the down payment on the booking date, then equal instalments. Two details that are easy to get wrong:

- Amounts are rounded to the currency and the last instalment takes the difference, so the schedule always adds up to the price exactly.
- Every due date is counted from one anchor date. Stepping from the previous due date drifts after a short month (31 Jan, 28 Feb, then 28 Mar); the tests caught exactly that.

Payments are recorded per instalment, in full with one click or partially by typing the amount received. When everything is paid the booking is marked fully paid and the unit sold. Cancelling releases the unit and cancels what is unpaid. The Recovery menu lists overdue instalments grouped by project.

## Security

| Group | Can do |
|---|---|
| Site staff | See the projects they are on, raise requisitions |
| Site engineer | Also give the first approval on their projects |
| Project manager | Also give the final approval and edit the BOQ of projects they manage |
| Administrator | Everything, on every project |
| Real estate: sales and recovery | Units, bookings, instalments (a separate category) |

Record rules limit projects, BOQ lines, requisitions and the budget report to projects where the user is on the site team, an engineer or the manager. A global rule keeps projects within the user's allowed companies.

## Tests

26 `TransactionCase` tests run inside Odoo (`construction_project_costing/tests/`):

- costing: BOQ amounts, project totals, only approved requisitions counting as actual, the budget view's numbers, over-budget warning and history note;
- requisitions: the full approval path with activities, every rule in the list above, record rules for site staff and for engineers and managers of other projects;
- property: schedule totals with awkward rounding, monthly and quarterly dates across month ends, one live booking per unit, the overdue job (and that it is safe to run twice), partial payments, completing a sale, cancelling.

CI (`.github/workflows/tests.yml`) installs the module into a fresh Odoo 17 database twice, with and without demo data, and runs the tests. It also runs Odoo's own translation-export test, which caught an f-string inside `_()` that would have broken translations.

Clicking through the demo in a browser found two more things the tests didn't: the demo users had no email address, so Odoo refused to post their approvals to the chatter (the test-user helper always sets one), and the graph stacked actual on top of budget.

## Run it

You need Docker.

```bash
git clone https://github.com/shakaibarsalan/odoo-construction-costing.git
cd odoo-construction-costing
docker compose up -d db
docker compose run --rm odoo odoo -d demo -i construction_project_costing --stop-after-init
docker compose run --rm --service-ports odoo odoo -d demo --db-filter=^demo$
```

Open http://localhost:8069 and sign in as `admin` / `admin`, or as one of the demo users to see each role: `storekeeper`, `engineer`, `manager` and `sales` (the password is the login). These exist only in a demo database.

Run the tests:

```bash
docker compose run --rm odoo odoo -d test -i construction_project_costing --test-enable \
  --test-tags /construction_project_costing --stop-after-init --log-level=test
```

To use it in your own Odoo 17, copy `construction_project_costing` into your addons path and install it from Apps.

## What it doesn't do

- No link to Odoo's Purchase, Inventory or Accounting apps. In a real deployment an approved requisition would become a purchase order or a stock picking, and actual cost would come from vendor bills and the analytic accounts, not from requisition amounts.
- Instalment payments are recorded on the schedule, not as accounting payments against invoices.
- One currency per company; no per-project currency, retention money, escalation or subcontractor measurement sheets.
- Built and tested on Odoo 17 only. Odoo 18 renamed `tree` views to `list` and changed a few APIs, so it would need a small port.

## License

LGPL-3.0, like Odoo Community. Written by Muhammad Shakaib Arsalan.
