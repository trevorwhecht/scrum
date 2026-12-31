OBSOLETE: both tests already skip when run as root on origin/main, since dfb05f8c (#2341, job 3539)

Evidence:
- `git show origin/main:tests/test_notes.py`: `test_memory_save_concurrent_and_failed_read_or_write` and `test_developer_folder_lists` each carry `@unittest.skipIf(os.geteuid() == 0, "root ignores file permissions")`, the same guard `tests/test_phone_photos.py`, `tests/test_claude_map.py` and `tests/test_owa_quote.py` use.
- `git log origin/main -S'root ignores file permissions' -- tests/test_notes.py` names one commit: dfb05f8c "Make the cloud-container test failures independent of no Chrome, root and Linux (#2341)".
- Run as root (uid 0) in this cloud container: `python3 -m unittest discover -s tests -p 'test_notes.py' -k test_developer_folder_lists -k test_memory_save_concurrent` gives `Ran 2 tests ... OK (skipped=2)`.
