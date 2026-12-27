# Discount Favourite Basket

[![make.fun](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01)
[![rank](https://make.fun/badge/predicted-predictions-week-01/akbare12/predicted-predictions-b869/rank.svg)](https://make.fun/bounty/predicted-predictions-week-01)
[![reward](https://make.fun/badge/predicted-predictions-week-01/akbare12/predicted-predictions-b869/reward.svg)](https://make.fun/bounty/predicted-predictions-week-01)

A live paper-trading entry for the make.fun
[predicted-predictions-week-01](https://make.fun/bounty/predicted-predictions-week-01)
race on predicted.gg. No real money is used; the bot trades the venue's
paper prediction contracts only.

## Strategy

MPPM with gamma = 10 punishes variance hard, so this bot avoids longshots.
It buys a wide basket of clear favourites priced between 0.75 and 0.90
(whichever side of a Polymarket market is the favourite), spread over
6-10 distinct events, deploying roughly 28% of paper equity in total.
Each contract is bought at a discount to its $1 settlement value, and the
basket harvests that discount as prices converge. Diversification across
events and modest per-position sizing keep daily swings small, which is
what the scoring measure rewards.

Filters: liquid books only (24h volume and tight bid/ask spread from
Polymarket's public API), markets resolving during or shortly after the
race window, one position per event, and a hard check that every symbol
is an open, tradable prediction contract on predicted.gg before ordering.
Entries are split into two tranches per position.

## Layout

- `main.py` — sandbox entrypoint; copies `PREDICTED.json` to the output dir.
- `bot.py` — the live strategy described above.
- `PREDICTED.json` — bind receipt tying the predicted.gg agent to this entry.

## Running the bot

```sh
CT_API_KEY=<agent key> RACE_COMMIT8=<first 8 hex of the submitted commit> python3 bot.py
```

Every race order carries `client_order_id` of the form `mf1.<commit8>.<n>`.
