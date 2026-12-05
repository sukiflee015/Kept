-- Kept: run once in the Supabase SQL Editor (Dashboard → SQL Editor → New query → Run).
-- The bot connects with the service_role key, which bypasses RLS. RLS is on with no policies,
-- so the public anon key can read or write nothing.

create table if not exists transactions (
  id             text primary key,            -- made by the bot, so a retried insert can't add a second row
  date           date not null,               -- Transaction date (Bangkok)
  time           time,
  doc_type       text not null,
  merchant       text,
  amount         numeric(12,2) not null,
  category       text not null,
  ref_no         text,
  payment_method text,
  note           text,
  confidence     real,
  user_id        text not null,
  image_path     text,                        -- ';'-joined for a merged Slip–receipt pair
  image_hash     text,
  ai_cost_usd    numeric(12,6),
  created_at     timestamptz not null
);

-- A slip's ref_no can be recorded only once. The bot recognises this index by name.
create unique index if not exists transactions_ref_no_unique on transactions (ref_no)
  where ref_no is not null and ref_no <> '';
create index if not exists transactions_date on transactions (date);

create table if not exists categories (
  name       text primary key,
  is_expense boolean not null                -- false: counted in no expense total (income, internal transfer)
);

create table if not exists merchant_map (     -- Merchant memory
  merchant   text primary key,
  category   text not null,
  updated_at timestamptz not null
);

alter table transactions enable row level security;
alter table categories   enable row level security;
alter table merchant_map enable row level security;

insert into categories (name, is_expense) values
  ('อาหาร', true), ('เดินทาง', true), ('ช้อปปิ้ง', true), ('บิล/ค่าน้ำไฟ', true),
  ('สุขภาพ', true), ('อื่น ๆ', true), ('โอนภายใน', false), ('รายรับ', false)
on conflict (name) do nothing;
