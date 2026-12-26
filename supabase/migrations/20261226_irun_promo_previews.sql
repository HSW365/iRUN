-- Owner clone promo drafts are private by default. No anonymous/public read policy.
insert into storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
values ('irun-promo-previews', 'irun-promo-previews', false, 52428800, array['video/mp4','image/jpeg'])
on conflict (id) do update set public = false, file_size_limit = excluded.file_size_limit,
  allowed_mime_types = excluded.allowed_mime_types;
