Cloud runner: prove mygirlfriendsbox builds in a real cloud run (Node 26)
Lane: fast
Update the live `scrum-cloud-runner` environment (`cloud_runner.py` setup/update) so it allows `nodejs.org` (added to ALLOWED_HOSTS in job 2959), run a real cloud job that builds mygirlfriendsbox, then change shop_project_excluded, cmd_cloud_claim, `Runs on:` handling and project.md as needed.
