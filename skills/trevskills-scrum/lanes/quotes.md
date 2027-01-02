# One With Arts quotes and mockups

Read this before any One With Arts quote or mockup is built or changed.

## Quotes

- **Build it on the dashboard.** A quote job creates the real quote (Admin Review, `POST /api/quotes/agent`, unsent) right away from the best reading of the order. Creating or changing an unsent quote never waits for a yes. Sending it to the customer still does, through `lanes/task.md` **Send approval.**
- **Ask after.** An open question (such as 1 or 2 colors) is asked after the quote exists, with its order number and link, and the answer is applied to that same quote.
- **Never just tell a quote.** No chat or job gives a total or says a quote is ready unless it comes from a quote that exists on the dashboard, and it names the order number. If the create fails, the job says no quote exists, gives the error and gives no total.
- **Site blanks only** (Trevor 2026-12-31, quote #610: "building quotes we use our blanks unlesss i specifically ask for going off finding new ones"). Follow the onewitharts.com blanks rule at the top of `trevskills-email/profiles/owa/blanks.md`: Trevor's pick wins, no vendor or web search for a new blank unless his request asks for it, and when nothing on the site fits the job stops and asks him, naming the closest site blanks and what does not match. A customer provided line is only for garments the customer really brings, never a stand in for an outside blank.
- **One quote per ask.** Never create a second quote for the same ask, including on a retry, resume or rework.
  - Before creating, look for the quote in the job's `report.md` and on the customer's recent quotes. An existing one is changed with `POST /api/quotes/agent/update` or in the quote builder.
  - Before the create call, save the request body to `$F/jobs/$ID/quote-request.json`. Send it with `Idempotency-Key: job-$ID`. A retry with no order number in `report.md` sends that saved body and key unchanged.
  - Append `Quote <number> <link>` to `report.md` as soon as the reply arrives.
  - A 409 that names an `orderId` (the open quote made today) means read that quote and change it if it is the same ask. `separateQuoteReason` is only for a different ask.
- **A returning customer gets their own past pricing** (Trevor 2026-12-29, order 616: "we alreadyt have all his screens made and kept also i give him a bundle deal so i bring the back prints into a cheaper catergory"). The create API charges full setup and the plain chart price, so before a total goes to anyone:
  - Read what the customer's last orders charged for setup and per print, and look in `trevskills-email/profiles/owa/customers.md` for a deal Trevor gave them. Only a deal found there or on those orders counts: never invent one.
  - Art that matches a print on an earlier order of theirs (same art, size and colors) uses the screen on file: no film or screen charge. A new or changed print keeps its setup.
  - Never use a discount for this (Trevor 2026-12-29: "i dont dig the discount i feel like if we have the screen alreeady we leave that out"). Screens on file means no setup line at all, and a bundle deal is each print's own price category.
  - Until the agent API can set those two, leave the quote unsent, and give Trevor the exact changes to make in the quote builder: the setup to take off and how many categories each print goes down. No total goes in a draft to the customer until the quote shows it.
- **Pantone when no ink is picked** (Trevor 2027-01-01, order 610: "we should always just Pantone match for them if no ink is selected"). Every screen print color gets an ink: the stock ink when close enough, else the number 1 Pantone match, on every line and location that color prints.
- **Every supplier before a best fit** (Trevor 2027-01-01, order 610: "did you scan all our other sources?"). A blank search covers AS Colour, S&S, SanMar, Rora Basics, Second Chances, Cotton Collective and Lane Seven before a best fit or "none" is named. The answer lists the suppliers checked, with fabric, country, cost and stock.

## Print placement

Trevor 2027-01-01, order 610: "fix our skill for makeing quotes so that never hapens agin for offf center".

- **Centered on the garment.** Before a quote is shown, open every mockup at full size. The art is centered on the garment itself, never on the photo: on a bag between its two side edges, on a shirt's center print between the body's side seams, on a cap on the center seam (front and back). A left chest or sleeve print follows its own spot. Height follows `trevskills-placement`. Off center is fixed in the quote builder before Trevor sees the quote.
- **Again after every blank, color or art change** (Trevor 2027-01-01). Changing the blank puts the print back at the default spot, so the check above runs again on that line (order 610: the tote print sat 0.8 in left, then the cap swap put the back text 1/4 in right).
- **Straight on photo** (Trevor 2027-01-01: "make sure our front print bkacgournd blnak image is the stragiht on not the side"). A front print's mockup uses the blank's straight on front photo and a back print's the straight on back photo, never a side or angled one. A blank whose stored photo is a side view gets its photo fixed first, not worked around.

## Customer art

- **Look first.** Before building a quote or mockup, open every print (front, back and sleeves) on that customer's last quotes and orders (`GET /api/quotes/agent/lines?orderId=<id>` and the order page's mockups), and reuse the real vector pieces, size and placement.
- **Their art only.** Never typeset, redraw or substitute a font for customer art. One exception (Trevor 2027-01-01): when the customer only has a PNG or JPG, set its lettering in the matching font on the first round instead of tracing it, as trevskills-vectorcraft SKILL.md "Customer art" says; with no matching font, show Trevor the closest one before it goes on a quote. If a piece is not there after that search, say which piece and stop the art work. No stand-in goes on a quote: the quote is created or kept with that print's art left off.
- **Compare before done.** Before it is called done, compare the new mockup beside the customer's last one for art, font, placement, garment and sleeve length, and run the existing mockup check (`GET /api/quotes/agent/link?orderId=<id>&mockups=1`) before a link goes out.
- **Run the centering check** (Trevor 2027-01-01, order 610). Before any quote link or mockup is shown, and again after every blank swap, run `python3 $HOME/.claude/skills/trevskills-scrum/owa_center.py --order=<id>`. A print it reports `OFF` is fixed first. A `chest print` or `could not measure` line is looked at by eye at full size and is never counted as passed.
