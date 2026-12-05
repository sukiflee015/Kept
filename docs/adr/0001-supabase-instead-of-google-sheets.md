# Supabase instead of Google Sheets for recorded data

The scope first put Transactions, Categories and Merchant memory in a Google Sheet, so the owner could edit on a phone and build pivots and charts. We moved them to Postgres on Supabase (free plan, Singapore region) because Sheets kept turning data into the wrong types — dates came back as locale strings or serial numbers, long ref numbers became floats — and could not enforce anything; Postgres gives real types, a primary key that makes a retried insert harmless, and a unique `ref_no` index as the last guard against duplicates.

**Consequences:** pivots and charts in Sheets are gone (charts wait for `/chart`; a CSV `/export` is the fallback if pivots are missed); edits happen in Supabase's Table Editor; the free project pauses after 7 idle days and must be restored by hand; the bot holds the `service_role` key and RLS stays on with no policies.
