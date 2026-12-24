create table if not exists public.inkrealm_profiles (
    id uuid primary key references auth.users (id) on delete cascade,
    display_name text not null check (char_length(display_name) between 1 and 60),
    created_at timestamptz not null default now()
);

create or replace function public.inkrealm_create_profile()
returns trigger
language plpgsql
security definer
set search_path = ''
as $$
begin
    insert into public.inkrealm_profiles (id, display_name)
    values (
        new.id,
        coalesce(
            nullif(trim(new.raw_user_meta_data ->> 'display_name'), ''),
            nullif(split_part(new.email, '@', 1), ''),
            'Inkrealm member'
        )
    )
    on conflict (id) do nothing;
    return new;
end;
$$;

drop trigger if exists inkrealm_auth_user_created on auth.users;
create trigger inkrealm_auth_user_created
after insert on auth.users
for each row execute procedure public.inkrealm_create_profile();

create table if not exists public.inkrealm_workspaces (
    user_id uuid primary key references public.inkrealm_profiles (id) on delete cascade,
    payload jsonb not null check (jsonb_typeof(payload) = 'object'),
    updated_at timestamptz not null default now()
);

create table if not exists public.inkrealm_updates (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references public.inkrealm_profiles (id) on delete cascade,
    author_role text not null check (author_role in ('author', 'reader', 'artist')),
    display_name text not null,
    title text not null default '' check (char_length(title) <= 100),
    body text not null check (char_length(body) between 1 and 5000),
    created_at timestamptz not null default now()
);
create index if not exists inkrealm_updates_created_idx
    on public.inkrealm_updates (created_at desc);

create table if not exists public.inkrealm_comments (
    id uuid primary key default gen_random_uuid(),
    update_id uuid not null references public.inkrealm_updates (id) on delete cascade,
    user_id uuid not null references public.inkrealm_profiles (id) on delete cascade,
    role text not null check (role in ('author', 'reader', 'artist')),
    display_name text not null,
    body text not null check (char_length(body) between 1 and 2000),
    created_at timestamptz not null default now()
);
create index if not exists inkrealm_comments_update_idx
    on public.inkrealm_comments (update_id, created_at);

alter table public.inkrealm_profiles enable row level security;
alter table public.inkrealm_workspaces enable row level security;
alter table public.inkrealm_updates enable row level security;
alter table public.inkrealm_comments enable row level security;

drop policy if exists "Users can read their profile" on public.inkrealm_profiles;
create policy "Users can read their profile"
    on public.inkrealm_profiles for select to authenticated
    using (auth.uid() = id);

drop policy if exists "Users can read their workspace" on public.inkrealm_workspaces;
create policy "Users can read their workspace"
    on public.inkrealm_workspaces for select to authenticated
    using (auth.uid() = user_id);
drop policy if exists "Users can create their workspace" on public.inkrealm_workspaces;
drop policy if exists "Users can update their workspace" on public.inkrealm_workspaces;

drop policy if exists "Users can read community updates" on public.inkrealm_updates;
create policy "Users can read community updates"
    on public.inkrealm_updates for select to authenticated
    using (true);
drop policy if exists "Users can create their updates" on public.inkrealm_updates;

drop policy if exists "Users can read community comments" on public.inkrealm_comments;
create policy "Users can read community comments"
    on public.inkrealm_comments for select to authenticated
    using (true);
drop policy if exists "Users can create their comments" on public.inkrealm_comments;

revoke all on public.inkrealm_profiles,
    public.inkrealm_workspaces,
    public.inkrealm_updates,
    public.inkrealm_comments
from anon, authenticated;
