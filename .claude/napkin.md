# Napkin - PMS MANAGER runbook (curated, not a log)

## Tag pictures
- sitemon.TagPhoto comes from db/40_tag_photos.sql, run by hand on the server (not created by the app). Until then Tools > Tag pictures says so and the Site Monitor 3D panel shows no pictures.
- Keys are the 3D map's tag key (model3d.json `k`) or, with no 3D map, the Site Monitor's mkey (upper case, no space - _ / .). Change one, change both.
- Pictures are shrunk by tools\tagpic.ps1 (System.Drawing) before saving; never store originals. Tk can't show JPEG, so the importer opens them in Windows' viewer instead of thumbnails.
