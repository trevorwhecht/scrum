Closed as obsolete, no code change.

obsolete: both tests already skip when run as root on origin/main, since dfb05f8c (#2341, job 3539)

Evidence: on origin/main, tests/test_notes.py marks test_developer_folder_lists and test_memory_save_concurrent_and_failed_read_or_write with `@unittest.skipIf(os.geteuid() == 0, "root ignores file permissions")` (commit dfb05f8c). Run as root in this container, both report skipped (Ran 2 tests, OK, skipped=2).
