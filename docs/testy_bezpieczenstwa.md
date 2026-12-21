# Testy bezpieczeństwa modułu `security`: macierz zagrożenie → test

Stan: CONTRACTS v0.4, gałąź `b/security-t3-4`. Uruchomienie: `python -m pytest tests/security -q`.
Pliki: `test_users.py` (U), `test_sessions_restore.py` (S), `test_store_audit.py` (A),
`test_hardening.py` (H), `test_crypto.py` (C), `test_concurrency.py` (K) są wcześniejsze;
`test_threat_matrix.py` (M), `test_rotation.py`, `test_backup.py`, `test_delete_mappings.py` są nowe.

Statusy: **pokryte** (test istniał), **dopisane** (nowy test, przechodzi), **luka** (znany błąd
w kodzie: test `xfail(strict=True)` opisuje poprawne zachowanie i zacznie przechodzić po naprawie;
po naprawie trzeba zdjąć znacznik `xfail`). Luk nie naprawiano bez zgody A (lista niżej).

## 1. Wstrzyknięcie SQL

| Zagrożenie | Test | Status |
|---|---|---|
| Payload w loginie (`authenticate`, `create_user`) | M `test_sqli_in_login` (10 wariantów, tabele nietknięte) | dopisane |
| Payload w haśle (traktowany jak dane) | M `test_sqli_in_password_is_just_data` | dopisane |
| Payload w `job_id` / `det_id` (`save`, `load`, `delete`, `audit`, `authorize_restore`) | M `test_sqli_in_job_id_and_det_id`; S `test_restore_invalid_job_id_rejected`; A `test_invalid_ids` | dopisane |
| Zapytania parametryzowane, znak `%` jako wildcard `LIKE` | M (payloady `%`, `job_%`); D `test_invalid_job_id_is_rejected_without_any_change` | dopisane |

## 2. Login: homoglify, znaki sterujące, bajt zerowy, długość

| Zagrożenie | Test | Status |
|---|---|---|
| Homoglify (cyrylica, pełna szerokość, długie „ſ”), spacja zerowej szerokości, RTL | M `test_create_user_rejects_odd_logins` | dopisane |
| Znaki sterujące, `\x00`, `\n`, `\t`, `\x7f` | M `test_create_user_rejects_odd_logins`; S `test_create_user_login_newline_rejected` | dopisane |
| Podszycie homoglifem pod istniejące konto | M `test_homoglyph_login_cannot_reach_existing_account` | dopisane |
| Długość: 3 i 64 znaki dozwolone, 2 i 65 nie | M `test_login_length_boundaries`, `..._rejects_odd_logins`; S `test_authenticate_odd_login_or_password_types` (100 000 znaków) | dopisane |
| Loginy różniące się wielkością liter to osobne konta | M `test_logins_differing_only_in_case_are_one_account` | luka (U-1, do decyzji A) |

## 3. Kod TOTP

| Zagrożenie | Test | Status |
|---|---|---|
| Zła długość, znaki spoza ASCII, białe znaki, typy | S `test_authenticate_bad_code_is_authentication_error_never_typeerror`, `test_restore_malformed_code_is_authentication_error`, `test_valid_code_with_whitespace_not_accepted` | pokryte |
| Ponowne użycie w tym samym kroku | U `test_totp_replay_rejected`; S `test_restore_code_cannot_be_reused` | pokryte |
| Krok poprzedni (okno ±1) | U `test_totp_clock_skew_one_step_ok` | pokryte |
| Krok następny | M `test_totp_next_step_is_accepted` | dopisane |
| Poza oknem (±2 kroki i więcej) | M `test_totp_outside_window_is_rejected`; U `test_expired_totp` | dopisane |
| Starszy krok po użyciu nowszego | M `test_totp_older_step_is_rejected_after_a_newer_one_was_used` | dopisane |
| Równoległe próby | K `test_parallel_same_totp_code_yields_exactly_one_session` | pokryte |

## 4. Blokada konta

| Zagrożenie | Test | Status |
|---|---|---|
| Wzrost opóźnienia (wykładniczy, z limitem) | H `test_lockout_grows_exponentially_and_is_capped` | pokryte |
| Brak blokady na stałe, reset po sukcesie | H `test_lock_expires_and_success_resets_level`; U `test_lockout_after_failures` | pokryte |
| Próby w czasie blokady jej nie przedłużają | H `test_attempts_during_lock_do_not_extend_it` | pokryte |
| Równoległe próby | K `test_parallel_wrong_attempts_cannot_exceed_lockout` | pokryte |
| Nieistniejący login: ten sam czas (liczba wywołań scrypt) | H `test_unknown_login_costs_same_scrypt_as_wrong_password`, `test_locked_account_still_does_password_work` | pokryte |
| Nieistniejący login: ten sam komunikat i kod co przy innych porażkach | U `test_unknown_user_same_error`; M `test_all_login_failures_look_the_same` | dopisane |

## 5. Sesje

| Zagrożenie | Test | Status |
|---|---|---|
| Manipulacja tokenem (każdy znak, wielkie litery, białe znaki, obcięcie) | M `test_every_single_character_change_of_token_is_rejected`, `test_token_variants_are_rejected`; S `test_get_session_garbage_token`, `test_session_object_cannot_be_forged` | dopisane |
| Wygaśnięcie | U `test_session_expires`; S `test_session_expires` | pokryte |
| `logout` (idempotentny, niezależny od innych sesji) | S `test_logout_invalidates_session`; M `test_sessions_are_independent` | dopisane |
| Zmiana roli w bazie obowiązuje od razu | S `test_role_change_in_db_applies_immediately`, `test_restore_role_demoted_after_login_is_denied` | pokryte |
| Usunięte konto unieważnia sesję | S `test_deleted_account_kills_session` | pokryte |
| Sesja przeżywa usunięcie i ponowne założenie konta o tym loginie | M `test_session_does_not_survive_recreation_of_the_account` | luka (L-3) |

## 6. `authorize_restore`

| Zagrożenie | Test | Status |
|---|---|---|
| Brak roli, rola sfałszowana w obiekcie | S `test_restore_denied_for_editor_is_audited`, `test_restore_role_taken_from_db_not_object`; A `test_recover_denied_for_forged_session` | pokryte |
| Zły kod, kod z logowania | S `test_restore_wrong_code_denied_and_counts_failures`, `test_restore_same_code_as_login_rejected_with_wait_code` | pokryte |
| Wpis audytu przy KAŻDEJ odmowie (sesja, rola, zły kod, kod zużyty, blokada) | M `test_restore_denial_is_audited_for_every_reason` | dopisane |

## 7. Audyt

| Zagrożenie | Test | Status |
|---|---|---|
| Modyfikacja wpisu | S `test_audit_modification_detected`; A `test_audit_chain_detects_tampering` | pokryte |
| Usunięcie wpisu ze środka | M `test_audit_deleting_an_entry_from_the_middle_is_detected` | dopisane |
| Obcięcie końca, obcięcie całości | S `test_audit_truncation_detected`, `test_audit_truncation_of_all_entries_detected` | pokryte |
| Dopisany sfałszowany wpis, zamiana wpisów | M `test_audit_forged_appended_entry_is_detected`, `test_audit_swapping_two_entries_is_detected` | dopisane |
| Przeliczenie łańcucha bez klucza | S `test_audit_chain_not_recomputable_with_plain_sha256` | pokryte |
| Podmiana kotwicy: brak, uszkodzona, cofnięta | S `test_audit_anchor_missing_or_tampered_detected` | pokryte |
| Kotwica z innego magazynu (inny klucz) | M `test_audit_anchor_from_another_store_is_rejected` | dopisane |
| Obcięcie końca + przywrócenie starej, poprawnej kotwicy | M `test_audit_truncation_with_rolled_back_anchor_is_detected` | luka (L-4) |
| Tylko dopisywanie (triggery) | A `test_audit_append_only` | pokryte |

## 8. Magazyn: blob

| Zagrożenie | Test | Status |
|---|---|---|
| Zmanipulowany blob (GCM: nonce, szyfrogram, tag) | C `test_tampered`; M `test_store_blob_tampering_is_detected` | dopisane |
| Blob przeniesiony do innego `det_id` | A `test_mapping_swap_detected` | pokryte |
| Blob przeniesiony do innego `job_id` (AAD) | M `test_store_blob_moved_to_another_job_is_detected` | dopisane |
| Pusty blob: zapis pustych danych, pusty/krótki wiersz w bazie | M `test_store_empty_and_large_payloads_roundtrip`, `test_store_empty_or_short_stored_blob_is_decryption_error`; C `test_too_short` | dopisane |
| Nie-bajtowe dane wejściowe | M `test_store_rejects_non_bytes_payload_and_stores_nothing` | dopisane |
| Zbyt duży blob (brak limitu) | M `test_store_rejects_oversized_blob` | luka (L-5) |
| Dane zaszyfrowane na dysku | A `test_mapping_roundtrip_and_encrypted_at_rest`; U `test_no_plaintext_password_or_secret_on_disk` | pokryte |

## 9. Ścieżki

| Zagrożenie | Test | Status |
|---|---|---|
| `job_id`, `det_id` jako ścieżki (`..`, `\`, `/`, `C:\`, `~`, `\x00`, spacja, długość) | M `test_path_like_ids_are_rejected` (14 wariantów) | dopisane |
| Identyfikatory dozwolone wzorcem (`..`, `.`, `con`, `NUL`) nie tworzą plików ani katalogów | M `test_ids_allowed_by_pattern_never_become_file_names` | dopisane |
| Końcowy `\n` w identyfikatorze (wzorzec z `match` i `$`) | M `test_ids_with_trailing_newline_are_rejected`, `test_audit_job_id_with_trailing_newline_is_rejected` | luka (L-1) |
| Nie-tekstowe identyfikatory dają `TypeError` zamiast `ValueError` | M `test_non_string_ids_raise_value_error` | luka (L-2) |
| ZIP-slip w kopii zapasowej | `test_backup.py::test_archive_with_path_traversal_or_unknown_name_is_rejected` | pokryte |

## 10. Uprawnienia plików (tam, gdzie system je wspiera)

| Zagrożenie | Test | Status |
|---|---|---|
| `master.salt`, `master.check`, `audit.anchor` | H `test_master_files_have_restrictive_permissions` | pokryte |
| `security.db`, katalog danych, plik kopii, magazyn po rotacji i po imporcie | M `test_every_file_of_the_store_is_private_after_all_flows` | dopisane |

Na Windows testy uprawnień są pomijane (brak bitów POSIX); ochronę zapewniają uprawnienia profilu
użytkownika. Podczas pisania testu wyszło, że `import_backup` tworzył pliki z domyślną maską;
poprawiono to w `backup.py` (0600).

## 11. Logi

| Zagrożenie | Test | Status |
|---|---|---|
| Hasła, sekrety TOTP, kody, klucze, treść mapowań, loginy, ścieżki w logach i na stdout/stderr podczas pełnych przepływów (w tym rotacja, kopia, import, usuwanie) | M `test_no_secret_appears_in_logs_or_output_during_all_flows` | dopisane |
| Log `perf` bez sekretów | H `test_scrypt_perf_log_has_time_but_no_secrets` | pokryte |
| Audyt bez danych osobowych | A `test_audit_sanitizes_pii`, `test_recover_ok_is_audited_without_content` | pokryte |

## 12. Wyjątki

| Zagrożenie | Test | Status |
|---|---|---|
| Żaden wyjątek (22 scenariusze: logowanie, sesje, magazyn, rotacja, kopia, uszkodzona baza, brak konfiguracji) nie ujawnia ścieżek, nazw plików, haseł ani danych | M `test_no_exception_reveals_paths_secrets_or_data` | dopisane |
| `configure()` z ścieżką będącą plikiem ujawnia ścieżkę w `FileExistsError` | M `test_configure_on_a_file_path_does_not_leak_the_path` | luka (L-6) |

Test sprawdza `str`, `repr` i `args` wyjątku. Łańcuch przyczyn (`__cause__`) w `SecurityError`
z rotacji i kopii (`from exc`) może zawierać `OSError` ze ścieżką, więc API i GUI nie mogą go
serializować (tylko `code` i komunikat).

## Luki wymagające zmiany kodu (propozycje, decyduje A)

| Id | Problem | Propozycja |
|---|---|---|
| L-1 | `store._ID` i `audit.JOB_ID` używają `match` i `$`, więc przepuszczają końcowy `\n` (`job1\n`). `delete_mappings` używa `fullmatch` i jest odporne. | `fullmatch` w `store._check_ids` i `audit.check_job_id` (zmiana jednej linii w każdym). Istniejące wpisy z `\n` trzeba sprawdzić. |
| L-2 | `save_mapping(5, ...)` rzuca `TypeError` (z wnętrza `re`) zamiast `ValueError`. | `isinstance(..., str)` w `_check_ids`. |
| L-3 | Sesja przeżywa usunięcie konta i przejmuje rolę nowego konta o tym samym loginie (np. stary token edytora daje rolę `authorized`). | W `_load_session` wymagać `sessions.issued >= users.created` (bez zmiany schematu) albo unieważniać sesje przy usuwaniu konta. |
| L-4 | Obcięcie końca logu razem z przywróceniem starej, poprawnej kotwicy nie jest wykrywane. | Ograniczenie architektury: kotwica musi być kopiowana poza maszynę (okresowy eksport `audit.anchor`) i porównywana. |
| L-5 | Brak górnego limitu rozmiaru blobu (ryzyko wyczerpania pamięci). | Stała `MAX_BLOB_BYTES` (np. 64 MiB) sprawdzana w `save_mapping`, a przy odczycie przed deszyfrowaniem. |
| L-6 | `configure()` przepuszcza `OSError` ze ścieżką w komunikacie. | Opakować w `ConfigError` z komunikatem bez ścieżki (przyczyna w `__cause__`). |
| U-1 | Loginy są rozróżniane wielkością liter (`Redaktor1` ≠ `redaktor1`). | Unikalność bez względu na wielkość liter albo logowanie tylko małymi literami. |

Do konsultacji, nie luka: `store._ID` dopuszcza identyfikatory `..` i `.`. Są bezpieczne, bo
dane trafiają tylko do jednej bazy (test w sekcji 9), ale warto je wykluczyć przy L-1.
