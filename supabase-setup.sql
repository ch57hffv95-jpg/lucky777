-- LUCKY777 Supabase setup
-- 用法：Supabase Dashboard > SQL Editor 貼上執行。
-- 執行前必須將下面兩個 placeholder UUID 換成真實 user UUID
-- （Dashboard > Authentication > Users，建立 Tsui 同皮皮兩個用戶後抄低 UUID）：
--   00000000-0000-0000-0000-000000000001  -> Tsui
--   00000000-0000-0000-0000-000000000002  -> 皮皮 (agent)
-- 另外記得喺 Authentication > Providers / Settings 關閉公開註冊 (Allow new users to sign up = off)，
-- 只保留呢兩個用戶。

-- 1) 單行 JSONB 狀態表 + version 樂觀鎖
create table if not exists public.app_state (
  id int primary key default 1 check (id = 1),
  data jsonb not null,
  version bigint not null default 1,
  updated_at timestamptz not null default now(),
  updated_by uuid
);

alter table public.app_state enable row level security;

drop policy if exists "app_state_select" on public.app_state;
create policy "app_state_select" on public.app_state
  for select to authenticated
  using (auth.uid() in (
    '00000000-0000-0000-0000-000000000001'::uuid,
    '00000000-0000-0000-0000-000000000002'::uuid
  ));

drop policy if exists "app_state_insert" on public.app_state;
create policy "app_state_insert" on public.app_state
  for insert to authenticated
  with check (auth.uid() in (
    '00000000-0000-0000-0000-000000000001'::uuid,
    '00000000-0000-0000-0000-000000000002'::uuid
  ));

drop policy if exists "app_state_update" on public.app_state;
create policy "app_state_update" on public.app_state
  for update to authenticated
  using (auth.uid() in (
    '00000000-0000-0000-0000-000000000001'::uuid,
    '00000000-0000-0000-0000-000000000002'::uuid
  ))
  with check (auth.uid() in (
    '00000000-0000-0000-0000-000000000001'::uuid,
    '00000000-0000-0000-0000-000000000002'::uuid
  ));

-- 唔俾 delete policy：任何人經 API 都刪唔到成行數據。

-- 2) Realtime：手機開住頁面都會收到更新
-- （如果 publication 已包含此表，呢句會報錯，可忽略該錯誤繼續）
do $$ begin
  alter publication supabase_realtime add table public.app_state;
exception when duplicate_object then null;
end $$;

-- 3) Private storage bucket 放卡圖
insert into storage.buckets (id, name, public)
values ('card-images', 'card-images', false)
on conflict (id) do update set public = false;

drop policy if exists "card_images_select" on storage.objects;
create policy "card_images_select" on storage.objects
  for select to authenticated
  using (bucket_id = 'card-images' and auth.uid() in (
    '00000000-0000-0000-0000-000000000001'::uuid,
    '00000000-0000-0000-0000-000000000002'::uuid
  ));

drop policy if exists "card_images_insert" on storage.objects;
create policy "card_images_insert" on storage.objects
  for insert to authenticated
  with check (bucket_id = 'card-images' and auth.uid() in (
    '00000000-0000-0000-0000-000000000001'::uuid,
    '00000000-0000-0000-0000-000000000002'::uuid
  ));

drop policy if exists "card_images_update" on storage.objects;
create policy "card_images_update" on storage.objects
  for update to authenticated
  using (bucket_id = 'card-images' and auth.uid() in (
    '00000000-0000-0000-0000-000000000001'::uuid,
    '00000000-0000-0000-0000-000000000002'::uuid
  ))
  with check (bucket_id = 'card-images' and auth.uid() in (
    '00000000-0000-0000-0000-000000000001'::uuid,
    '00000000-0000-0000-0000-000000000002'::uuid
  ));

drop policy if exists "card_images_delete" on storage.objects;
create policy "card_images_delete" on storage.objects
  for delete to authenticated
  using (bucket_id = 'card-images' and auth.uid() in (
    '00000000-0000-0000-0000-000000000001'::uuid,
    '00000000-0000-0000-0000-000000000002'::uuid
  ));

-- 4) Data API grants（新 project 預設唔自動 grant，要自己俾）
grant select, insert, update on public.app_state to authenticated;
grant select, insert, update, delete on public.app_state to service_role;
