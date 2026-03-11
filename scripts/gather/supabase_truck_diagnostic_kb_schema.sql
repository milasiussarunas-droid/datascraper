-- Optional: run this in Supabase SQL editor to create the table expected by ingest_volvo_pack.py
-- Table: truck_diagnostic_kb (Volvo selective ingestion)

create table if not exists truck_diagnostic_kb (
  id uuid primary key default gen_random_uuid(),
  brand text not null,
  canonical_fault_code text not null,
  display_code text,
  raw_code text,
  spn text,
  fmi text,
  title text,
  description text,
  subsystem text,
  severity text,
  driveability text,
  driver_checks text,
  shop_checks text,
  source_document_title text,
  brand_override_notes text,
  is_partial boolean not null default false,
  provenance jsonb,
  created_at timestamptz default now(),
  updated_at timestamptz default now(),
  constraint truck_diagnostic_kb_canonical_unique unique (canonical_fault_code)
);

create index if not exists idx_truck_diagnostic_kb_brand on truck_diagnostic_kb(brand);
create index if not exists idx_truck_diagnostic_kb_canonical on truck_diagnostic_kb(canonical_fault_code);
create index if not exists idx_truck_diagnostic_kb_is_partial on truck_diagnostic_kb(is_partial);

comment on table truck_diagnostic_kb is 'Truck diagnostic knowledge base; populated by gather ingest_volvo_pack (and future brand ingestors).';
comment on column truck_diagnostic_kb.is_partial is 'True for SPN-only or other partial diagnostic knowledge (e.g. no FMI); not full fault certainty.';
