# LuvBox 1.14.2 개발 안내

현재 앱은 Windows용 PySide6 + Qt Quick 단일 UI입니다. 기본 실행은 저장 화면이며, 같은 앱에서 X 연결·저장·갤러리·설정을 사용합니다. 최신 검사 결과는 [검증 기록](verification.md), 유지하는 보안 경계는 [보안 검토](security-review.md), 측정 방법은 [성능 안내](performance.md)를 참고하세요.

## 준비와 실행

Windows 10·11 64비트와 Python 3.12 이상을 사용합니다. 저장소를 새로 받았다면 Git LFS의 글꼴·FFmpeg 실제 파일을 복원합니다.

```powershell
git lfs pull
.\setup.ps1
.\run.bat
```

Python 위치를 지정하려면 `setup.ps1 -PythonPath 'C:\경로\python.exe'`를 사용합니다. 준비 스크립트는 `.venv`에 `requirements-dev.txt`를 설치하되 `requirements-lock.txt`의 고정 버전을 적용하고, ExifTool을 준비해 번들 FFmpeg를 확인합니다. UI·다운로드 실행에 별도 서버나 X 개발자 API 키는 필요하지 않습니다. Node.js는 선택적 브라우저 확장 검사(WebCrypto 호환 하네스, 설치된 Chrome·Edge에서 실제 확장을 돌리는 `tests/browser_extension_real_check.js`)에만 사용합니다.

Python은 현재 각 계열의 3.12.16·3.13.18·3.14.10·3.15.2 이상을 사용합니다. `check_build_inputs.py --python-only`로 자산 없이 확인할 수 있으며 준비·빌드도 같은 기준으로 검사합니다. 1.3.4 Windows 빌드는 Astral python-build-standalone 20261026의 CPython 3.12.16 x64를 프로젝트의 `.python/`에 두고 기존 `.venv`를 `python.exe -m venv --upgrade .venv`로 갱신했습니다. 시스템 전역·Codex Python은 변경하지 않습니다. `.python/`은 개인 가상환경의 기반이므로 사용하는 동안 보존하며 Git·배포 소스에는 넣지 않습니다. 원본 자산 SHA-256은 `590dfcbe3a34c07301e6332e13e2188b98655cd072b08afa45a7998dc4c22bc5`입니다.

대응하는 Python 전체 배포의 빌드 메타데이터·원본 라이선스는 `tools/python/`에 보존하고 릴리스에 동봉합니다. 다른 Python 배포로 빌드할 때는 그 배포의 라이선스와 구성요소 고지도 확인하세요.

콘솔에서 실행하려면 `.\.venv\Scripts\python.exe entry.py`를 사용합니다. 제품 버전의 기준은 `luvbox/__init__.py`입니다. Pillow 13.0.0, certifi 2026.10.19, setuptools 84.1.0의 보안 수정은 고정 의존성과 함께 유지합니다.

## 코드 구조

| 위치 | 역할 |
| --- | --- |
| `entry.py`, `luvbox/qt_app.py`, `assets/qt/` | 실행 진입점, Qt 앱 제어와 QML 화면 |
| `qt_tray.py`, `window_frame.py`, `single_instance.py` | 트레이 아이콘과 메뉴, Windows 11의 창 모서리·테두리, 다시 실행하면 이미 켜진 창을 여는 단일 실행 |
| `assets/qt/Theme.qml`, `qmldir`, `Flat*.qml`, `Card.qml`, `Glow.qml`, `DialogButtons.qml`, `SettingRow.qml`, `WrapRow.qml`, `PreviewMetadataButton.qml`, `PreviewTagChip.qml`, `FilterChipCombo.qml`, `GridBandSelection.qml`, `PreviewShortcuts.qml`, `BatchTagDialog.qml` | 테마 값 한 곳, 화면이 함께 쓰는 버튼·입력·메뉴·필터 칩·태그 칩·대화상자 틀·카드·붉은 빛·공통 끌기 선택·미리보기 단축키 |
| `qt_accounts.py`, `qt_browser_setup.py`, `browser_discovery.py`, `login.py`, `browser_bridge.py` | 연결 승인·확장 설치 안내·DPAPI 계정 보관 |
| `qt_download.py`, `qt_saved_preview.py`, `download_service.py`, `core.py`, `review.py` | 저장 상태·선택적 첫 장면, 별도 worker와 IPC, 실제 다운로드와 저장 여부 확인 |
| `qt_library.py`, `qt_gallery.py`, `qt_wheel.py`, `duplicates.py` | 읽기 전용 갤러리, 썸네일·스크롤·휠 입력, 중복 탐지(완전 일치, 선택 시 픽셀 확인) |
| `clip_model.py`, `clip_classifier.py`, `ai_profile.py`, `tag_learner.py`, `assets/qt/AiTagManagerDialog.qml` | 로컬 AI 태그: SigLIP 2 이미지 특징(768차원, 모델 파일은 첫 분류 때 내려받음)과 기본 5개 태그의 zero-shot 점수, 모든 보관함이 함께 쓰는 AI 태그·학습 예시·학습 결과(`%LOCALAPPDATA%\LuvBox\ai-profile\profile.sqlite3`, 표준 라이브러리만 사용), 태그별 학습(예시 0장 zero-shot·1~4장 닮은 사진·5장 이상 로지스틱 회귀)과 채점, AI 태그 관리 화면 |
| `ai_pipeline.py` | 갤러리와 폴더 정리가 함께 쓰는 AI 태그 단계: 가르친 사진 먼저 특징 만들기, 공통 프로필의 예시 맞추기, 예시가 바뀐 태그 다시 학습, 나머지 특징을 만들며 바로 채점, 규칙이 바뀌었으면 전체 다시 채점 |
| `local_store.py`, `local_deletion.py`, `qt_local_folder.py`, `assets/qt/LocalFolderView.qml` | ‘폴더 정리’ 탭: 이 PC의 폴더를 갤러리처럼 보기. 폴더 안에는 아무것도 쓰지 않고 목록·해시·특징·태그·‘중복 아님’ 표시를 `%LOCALAPPDATA%\LuvBox\local-folders\<폴더 키>.sqlite3`에 둠(크기·수정 시각이 같은 파일은 다시 계산하지 않음, 링크·정션·앱 데이터 폴더는 들어가지 않음, 클라우드에만 있는 파일은 열지 않음), 갤러리와 같은 확인을 거치는 휴지통 이동, 갤러리 컨트롤러를 물려받은 화면 컨트롤러(타일 키 `g<세대>_lf_<번호>`, 썸네일 제공자 `localthumbs`) |
| `unsaved_preview.py` | 저장하지 못한 미디어의 작은 미리보기 한 장을 X 이미지 서버에서 받아 로컬 캐시에 보관 |
| `app_settings.py`, `settings.py`, `file_mutex.py`, `qt_schedule.py`, `scheduled.py`, `activity.py` | 설정·일일 예약·수동/자동 실행 결과와 프로세스 간 변경 보호 |
| `history.py`, `storage.py`, `recovery.py`, `deletion.py`, `recycling.py`, `qt_management.py` | 기록·갤러리 필터의 읽기, 경로 승인·이전·사본·복구와 휴지통 이동 |
| `activity.py`, `run_history.py`, `unsaved.py`, `qt_records.py` | 실행 결과 기록부, 실행 기록 병합 조회, 저장 못 한 미디어 기록부와 설정 › 고급의 목록·다시 저장 |
| `preview.py`, `thumbcache.py`, `media.py` | 로컬 미리보기·캐시와 GIF 변환 |
| `metadata.py`, `file_safety.py`, `process_limits.py`, `protection.py`, `user_errors.py` | 출처·작성자 기록, 링크·태그 정규화 공용 검사, 외부 도구 제한과 X 요청 보호, 사용자 오류 경계 |
| `tools/launcher/Launcher.cs`, `tools/build_launcher.py`, `launcher.py`, `tools/draw_splash.py`, `assets/splash/` | `LuvBox.exe` 실행기(한 번 풀기·시작 화면), 한 파일로 묶기와 꼬리표 형식, 시작 화면 그림 |
| `updater.py`, `qt_updater.py`, `assets/qt/UpdateNotice.qml` | 최신 릴리스 확인, 받기·검증·교체, 알림과 설정의 업데이트 항목 |
| `selftest.py`, `qt_smoke.py`, `tools/check_*startup.py`, `tools/package_release.py` | 격리 검사와 배포 파일(단일 EXE·체크섬·소스·라이선스 ZIP) 만들기 |

Qt 객체와 QML 상태는 UI 스레드에서 다룹니다. 파일·DB·네트워크 작업은 작업 스레드나 별도 worker에서 처리하고, 신호·큐·JSON 메시지로 결과를 전달합니다. 이전 작업의 썸네일 결과는 generation으로 구분하며, 진행 이벤트는 제어 이벤트의 순서를 보존하면서 합칩니다. 종료 시 실행 중인 작업과 파일 핸들을 정리합니다.

메인 창은 기본 Windows 제목 표시줄 대신 `WindowButton.qml`과 `WindowResize.qml`을 사용합니다. 제목 줄 드래그와 가장자리 크기 변경은 Qt의 `startSystemMove`·`startSystemResize`에 맡깁니다. 창의 닫기 이벤트는 위치를 기억하고 숨기기만 합니다. `qt_tray.TrayController`의 열기·설정·종료 메뉴에서 종료할 때만 `requestClose`로 정리하며, 업데이트 재시작도 이 경로를 씁니다. `shutdownStarted`가 위치를 저장하고 `shutdownFinished`가 트레이와 이벤트 루프를 정리합니다. Windows에서 숨긴 최대화 창을 바로 `showMaximized`하면 복원이 되지 않아, 숨긴 동안 네이티브 상태와 보통 크기를 복구한 뒤 다시 최대화합니다. 팝업은 제목 줄 아래 `popupHost`에 놓아 창 버튼을 가리지 않습니다. 숨김·최소화 중 열린 미리보기의 재생은 멈추고, 새 저장 확인 요청은 트레이의 창을 다시 보여 줍니다.

1.11.2부터 한 사람(데이터 폴더와 Windows 세션)에 LuvBox 하나만 돕니다(`single_instance.InstanceGuard`, `qt_app.launch`에서 시작 검사 밖일 때만). 처음 뜬 앱은 세션 이름공간의 뮤텍스 `Local\LuvBox-instance-<해시>`를 실행 내내 소유하고, 같은 이름의 로컬 소켓(`QLocalServer`, 같은 Windows 사용자만 접근)에서 `show` 요청 한 가지만 받습니다. 해시는 `세션 번호 + NUL + normcase(데이터 폴더)`의 SHA-256 앞 32자리이며, 이후 버전이 이전 버전을 찾아야 하므로 바꾸지 않습니다(`tests/test_single_instance.py`가 고정). 다음 실행은 뮤텍스가 이미 소유돼 있으면 소켓으로 `show`를 보내고, 받는 쪽 프로세스에 `AllowSetForegroundWindow`로 앞으로 나올 권리를 넘긴 뒤 `ok`를 받으면 컨트롤러를 만들지 않고 0으로 끝납니다(실행기의 시작 화면도 그때 닫힙니다). 받는 앱은 `TrayController.show`로 창을 엽니다. 닫는 중인 앱은 `shutdownStarted`에서 듣기를 멈추고, `launch`의 끝(업데이트 재시작을 띄우기 전)에 뮤텍스를 놓습니다. 그 사이의 실행은 뮤텍스를 기다렸다가 스스로 첫 앱이 되며, 30초 안에 답도 끝남도 없으면 예전처럼 창을 따로 열고, 앞의 앱이 끝나면 이름을 넘겨받습니다. 비정상 종료로 버려진 뮤텍스는 바로 넘겨받습니다.

트레이에 켜 둔 동안 예약 저장(다른 프로세스)이 끝나는 일이 흔해져, `ApplicationController.checkScheduledRun`이 60초마다, 그리고 트레이에서 창을 열 때 `last-scheduled.json`의 크기·수정 시각만 봅니다. 그 순간 파일을 읽지 못하면 시각을 기억하지 않고 다음에 다시 읽습니다. 읽히면 실행 기록과 개수를 다시 읽고, 그 실행이 저장한 것이 있으면 앱에서 한 저장이 끝났을 때와 같게 남은 사진을 분류하고 갤러리를 다시 읽거나(다른 화면일 때) ‘새 사진 보기’ 버튼을 켭니다(갤러리를 보는 중일 때).

즐겨찾기만 보는 중 즐겨찾기를 해제하거나, 미리보기에서 현재 내 태그·AI 분류 조건을 바꾸는 태그 편집을 하면 목록을 다시 읽습니다. DB의 필터 결과와 모델의 불러온 행 수가 어긋나면 다음 페이지의 마지막 사진이 누락되기 때문입니다. 필터에 영향이 없는 태그 편집은 `_settle`로 열린 사진과 분류별 개수만 갱신합니다. `tests/test_gallery_filter_edits.py`는 7장을 3장씩 읽으며 네 편집 경로의 마지막 사진과 원본 파일 보존을 검사합니다.

갤러리에서 보낸 휴지통 이동은 저장 폴더의 기록 사본과 이 PC의 기록 백업을 바로 쓰지 않습니다(`run_deletion(settle=False)`). `ManagementController`의 작업 스레드가 마지막 작업 뒤 `_SETTLE_AFTER`초(20초) 동안 조용하면 한 번, 그리고 앱을 닫을 때 `deletion.settle_records`로 씁니다(저장이 도는 중이면 저장이 끝에 쓰므로 건너뜁니다). 1.10.7까지는 삭제 한 번마다 기록 전체를 두 번 복사했습니다. 테스트나 자체 점검처럼 `run_deletion`을 직접 부르면 지금처럼 그 자리에서 씁니다.

휴지통 이동이 끝나면 목록을 다시 읽지 않고 옮긴 행만 모델에서 뺍니다(`GalleryModel.removeKeys`, `LibraryController.removeDeleted`). 걸러 보던 표시(즐겨찾기, 내 태그, AI 분류)를 풀어 사진이 필터에서 빠질 때도 같은 방법으로 그 타일만 뺍니다(1.10.8; 뺄 수 없을 때만 목록을 다시 읽습니다). 다음 페이지는 마지막으로 보인 행 뒤에서 이어지므로 저장소는 커서 앞의 행 수만 줄입니다(`LibraryRepository.forget`). 실패·미처리 파일이 있는 결과, 불러오는 중인 페이지, 중복 사진 보기, 32곳을 넘게 흩어진 선택은 이전처럼 전체를 다시 읽습니다. 폴더 전체 작업(자동분류·중복 검사·가르치기·AI 태그 초기화)이 끝날 때도 결과가 현재 필터를 바꾸는 경우에만 다시 읽고, 그 밖에는 열린 항목만 다시 조회합니다(`_settle`). 미리보기의 불러오는 표시는 열린 항목의 조회(`selectionBusy`)만 따르며 폴더 전체 작업의 `busy`와 구분합니다. 갤러리 썸네일 디코딩 작업 수는 논리 코어의 절반을 2~4개 범위로 씁니다.

‘중복 아님’은 묶음 전체에도, 묶음 안의 사진 몇 장에도 할 수 있습니다. 묶음 전체는 `HistoryStore.set_duplicate_group_distinct`가 그 묶음의 파일 집합을 `catalog_meta`에 적고 `duplicates.split_distinct`로 묶음을 다시 나눕니다. 한 집합에 함께 든 두 파일은 서로의 사본이 아니고, 그렇게 끊긴 뒤에도 다른 파일로 이어진 것끼리만 묶음으로 남습니다(그래서 새 파일이 같은 묶음에 들어오면 모두 다시 보입니다). 빠진 파일은 묶음 번호를 음수로 지녀, 되돌리기·초기화가 다시 검사하지 않고 원래 묶음으로 돌려놓습니다. `save_clusters`가 검사 결과를 저장할 때마다 같은 규칙을 적용하므로, 묶음을 읽는 곳(`cluster_id>0`)은 바꿀 것이 없습니다.

사진 몇 장만 빼는 것은 `set_duplicate_photos_distinct`입니다(한 묶음의 일부여야 하며, 전부면 묶음 표시를 씁니다). `duplicate_distinct_photos`에 (뺀 사진들, 그때의 묶음 전체)를 적고, 나눌 때는 `_distinct_with`가 뺀 사진과 묶음의 다른 파일 하나하나를 짝으로 풀어 묶음 표시와 함께 `split_distinct`에 넘깁니다. 그래서 뺀 사진은 혼자가 되고 나머지는 서로 이어진 채 남습니다. 묶음을 다시 나누는 곳(`_regroup`을 부르는 모든 곳과 `save_clusters`)은 반드시 두 표시를 합친 것을 써야 합니다. 묶음 표시만 넘기면, 뺀 사진이 표시 없는 파일로 보여 다른 파일들을 다시 이어 붙입니다(`tests/test_duplicate_photos_distinct.py`의 ‘나머지를 묶음으로 표시해도 뺀 사진은 돌아오지 않는다’가 이를 고정합니다). 표시 수(`distinct_duplicate_count`)는 두 종류를 더한 값이고, 되돌리기는 마지막 표시의 종류에 맞는 쪽을, 초기화는 둘 다 지웁니다.

중복 보기의 카드는 `DuplicateGroupModel`(`library.duplicateGroupModel`)에서 그립니다. 목록이 바뀌면 `adopt`가 묶음 번호로 비교해, 남는 묶음의 순서가 같을 때는 빠진 줄을 지우고 돌아온 줄을 제자리에 넣고 내용이 달라진 줄만 다시 그립니다. 그 밖의 변화(다른 필터, 새 검사)는 새 목록으로 보고 처음부터 그립니다. 표시·되돌리기·휴지통 뒤에는 갤러리 모델을 처음부터 다시 읽는데(`_refresh(keep_place=True)`, 공개 `refresh()`도 같습니다), 그동안 카드는 이전 것을 그대로 두고(`duplicatesSettling`, 화면은 이때 카드의 버튼과 선택을 막습니다) 이전에 읽었던 줄 수만큼 다시 읽힌 뒤에 한 번에 비교합니다. 그래서 목록이 비었다 차는 일이 없고 화면이 보던 자리에 머뭅니다. 필터를 바꾸는 등 다른 목록을 여는 `_refresh` 호출은 `keep_place`를 주지 않습니다. 1.10.4부터 중복 보기에서 즐겨찾기를 바꿀 때도 같은 붙잡기를 쓰고(`keep_opened`), 열어 둔 사진과 고른 사진을 카드를 다시 읽은 뒤 새 키로 다시 찾아 엽니다(그 사이 미리보기는 기다리고, 사진이 목록을 떠났으면 닫힙니다). 선택한 사진에 태그를 더할 때는 목록을 다시 읽지 않습니다(`_settle`). 태그가 지금 보는 AI 분류와 이름이 같을 때만 다시 읽는데, 그 태그가 AI 분류를 사람이 붙인 태그로 바꾸기 때문입니다. 갤러리 모델이 처음부터 다시 읽히면(정렬·필터·검색, `modelReset`) 격자의 강조(`currentIndex`)를 지워, 아무도 고르지 않은 사진이 Enter·Space·F·Delete를 받지 않게 합니다. 제자리에서 빼는 줄(휴지통)은 강조를 그대로 둡니다. 갤러리 도구 줄의 목록과 칩은 `focusPolicy: Qt.TabFocus`라 마우스로 고른 뒤에도 방향키·Space·Esc가 사진 격자로 가며, Tab으로는 닿습니다. 작성자·해시태그·내 태그 목록은 `FlatCombo.typeAhead`로 앞의 `@`·`#`를 빼고 1초 안에 친 글자를 이어 찾고, 닫힌 목록에서는 글자가 목록을 열기만 하고 필터를 바로 바꾸지 않습니다.

저장한 사진의 자동 AI 분류는 갤러리 컨트롤러가 맡습니다. 저장이 끝나거나 보관함을 열면 `classifyNewPhotos`가 잠시 뒤 `LibraryRepository.auto_ai_pending`으로 할 일이 있는지 먼저 묻고(모델 파일이 없으면 `clip_model.model_file_present`에서 끝나며, 이때는 numpy·onnxruntime을 불러오지 않습니다), 있을 때만 `scan_ai_tags(download=False)`를 실행합니다. 다른 작업이 돌고 있으면 끝난 뒤 다시 묻습니다. 예약 실행은 `scheduled._classify_saved`가 같은 검사를 10분 한도로 돌리고, 실패해도 저장 결과는 바꾸지 않습니다.

**시작 경로는 `clip_classifier`를 불러오지 않습니다.** 분류 이름(`CATEGORIES`·`CATEGORY_NAMES`·`CATEGORY_IDS`)은 `clip_model.py`에 있고, 화면(`aiCategories`)·분류별 개수(`ai_counts`)·필터(`setAiFilter`)·가르치기 요청(`_queue_teach`)은 거기서 읽습니다. `clip_classifier`를 불러오면 numpy와 onnxruntime이 함께 올라오고(이 PC에서 약 0.3초), onnxruntime은 그때 `platform.system()`으로 Windows에 WMI 질의를 합니다. 1.9.7까지는 창을 만드는 동안 GUI 스레드와 보관함 작업 스레드가 동시에 이 모듈을 불러왔고, WMI 답이 늦으면 GUI 스레드가 모듈 잠금을 기다리며 멈췄습니다. `clip_classifier`·numpy·onnxruntime은 실제로 분류하거나 비슷한 사진을 비교하는 작업 안에서만(작업 스레드에서) 불러오고, GUI 스레드가 부르는 코드에는 넣지 않습니다. `tests/test_startup_imports.py`가 이를 고정합니다(창을 열고 분류로 걸러 본 뒤에도 세 모듈이 올라오지 않았는지 확인). `history._AI_CATEGORIES`는 카탈로그가 스스로 검사하려고 가진 같은 이름의 사본이며, 같은 테스트가 둘이 같은지 봅니다.

중복 묶음은 SHA-256과 크기가 같은 파일입니다(`duplicates.cluster_images`). `near`를 켜면 dHash가 4비트 이내인 후보를 32×32 RGB 축소본으로 비교해 평균 1%·99번째 백분위 6%·최대 15% 이내이고 가로세로 비율이 1% 이내일 때만 묶습니다. 평균만 보면 같은 틀에서 크게 바뀐 그림도 통과하므로 부분 차이를 함께 봅니다. 수십 px 높이의 글자는 이 크기에서 회색으로 뭉개져 이 단계로는 가르지 못합니다. 1.10.4부터 이 32×32 비교를 통과한 후보는 작은 쪽 파일의 크기 그대로(화소 수로 2048×2048까지, LANCZOS와 BOX 축소 중 하나라도 맞으면) 회색으로 다시 비교해 10px 창마다 평균 차이×(1−SSIM 구조항)이 0.035를 넘는 창이 하나라도 있으면 묶지 않습니다(`duplicates.same_in_detail`). 작은 쪽이 화소 수로 4096×4096을 넘거나 읽을 수 없으면 묶지 않습니다. 이 비교도 아주 작은 글자 하나만 다른 그림은 놓칠 수 있어(실험에서 비교 크기 기준 약 18px 이하 글자 한 자, 6~7px 글자면 한 단어) 묶음 표시에만 쓰고, 휴지통 이동의 근거로는 쓰지 않습니다. 중복 보기는 묶음 안에서 자기보다 앞 순서의 파일(남길 사진 포함)과 SHA-256이 같은 것만 **사본**(`cluster_copy`, `HistoryStore._ranked_duplicates`), 나머지는 **비슷함**으로 표시하며, **사본 선택**·**사본 일괄 선택**은 사본만 고릅니다. 1.10.6부터 비슷함 한 장은 사람이 남길 사진과 나란히 보고 확인한 뒤에만 보낼 수 있습니다: 카드의 **비교**와 미리보기의 **남김과 비교 후 휴지통으로**(Delete)가 `ManagementController.prepareAlikeDelete` → `LibraryRepository.alike_manifest`를 부르고, 이 함수는 중복 보기가 내준 비슷함 사진(남길 사진·사본·묶음 밖·없는 파일은 거절)과 그 묶음의 첫 사진을 읽어, 다른 파일인지(실제 경로·장치/파일 번호)와 32×32 비교·`same_in_detail`을 확인한 뒤 한 줄짜리 목록(`_alike_keeper`, 보여 준 때의 `_alike_keeper_signature`)과 화면용 정보(`AlikeConfirmation.qml`)를 돌려줍니다. `run_deletion`은 이 줄을 목록 전체가 그 한 줄이고 `_copy_keepers`가 없으며 `deletion.kept_alike`가 통과할 때만 옮깁니다(남길 사진이 보여 준 그 파일 그대로이고, 이 사진과 다른 파일이며, 이 사진도 그대로이고, 두 비교를 지금 다시 통과하고, 읽는 동안 둘 다 바뀌지 않았을 것). 그 밖에는 그대로 두고 `protected`로 셉니다. `_copies_only`와 `kept_copy`는 바뀌지 않았습니다. 정확히 같은 파일만 묶는 기본 방식에서는 남길 사진 밖의 모든 사진이 사본이라 바뀐 것이 없습니다. 묶음을 만든 방식은 `catalog_meta`의 `duplicate_rule`(`exact`·`near`)에 남기며, 이 값이 없는 1.6.x 묶음은 처음 읽을 때 저장된 파일 해시로 다시 계산합니다(`HistoryStore.regroup_exact_duplicates`). 중복 보기는 `duplicate_page`가 묶음 순서로 읽고 남길 사진(즐겨찾기, 큰 파일 순)을 SQL에서 정하므로 필터가 묶음 일부를 가려도 사본이 남길 사진으로 바뀌지 않습니다.

통계는 `statisticsLoaded = Signal("QVariantMap")`으로 보냅니다. `Signal(object)`로 보낸 dict는 QML에서 필드를 읽을 수 없어 1.6.x의 통계 창은 값을 표시하지 못했습니다. QML로 dict를 보내는 신호는 `QVariantMap`·`QVariantList`로 선언하고, 실제 QML에서 값이 보이는지 장면 테스트로 확인합니다.

휠은 갤러리가 `GalleryWheel`(한 칸 ≈ 타일 높이의 0.6배, 최소 120px), 그 밖의 스크롤 영역이 `SmoothWheel`(120px)을 쓰며 둘 다 같은 방향으로 200ms 안에 이어지면 0.5씩 4배까지 빨라집니다. 새 스크롤 영역에는 `SmoothWheel { flickable: … }`을 넣습니다. 갤러리 그리드는 `interactive: false`이고 끌기는 `DragHandler`가 사각형 선택으로 처리합니다.

### 화면 모양과 테마

색·간격·모서리·글자 크기·컨트롤 높이는 `assets/qt/Theme.qml` 한 파일에 있습니다. `qmldir`이 이 파일을 싱글턴으로 선언하므로 같은 폴더의 QML은 `Theme.accent`처럼 바로 읽습니다. `qmldir`이 빠지면 화면이 뜨지 않으므로 소스 ZIP과 빌드 기록의 파일 목록에 넣었습니다(`package_release.project_source_files`). 다른 QML 파일에는 색 글자(`"#…"`)와 숫자로 쓴 글자 크기·모서리를 두지 않으며, 테마에서 읽는 이름이 실제로 있고 테마의 이름이 모두 쓰이는지까지 `tests/test_qt_theme.py`가 검사합니다.

- **버튼**(`FlatButton`의 `tone`): `primary`는 화면·대화상자마다 하나뿐인 주 동작, 기본 `quiet`는 보통 동작, `ghost`는 물러나 있어야 하는 동작(닫기 옆의 보조 버튼, 제목 줄의 통계·단축키), `danger`는 다른 동작 사이에 놓인 지우는 동작, `chip`은 켜고 끄는 필터, `soft`는 주 동작이 따로 있는 화면에서 눈에 띄어야 하는 동작(업데이트 알림), `nav`는 화면 탭입니다. 목록 줄이나 상태 줄 안의 버튼은 `compact`, 한 줄을 다 쓰는 주 동작은 `large`를 씁니다. 풍선말은 `tip`에 적습니다. 0.5초 머물러야 나오고, 누르면 포인터가 나갔다 올 때까지 나오지 않습니다.
- **대화상자**: `FlatDialog`(제목·덧말·`banner`, 같은 여백, 카드 배경)와 `DialogButtons`(오른쪽 정렬, 주 동작이 먼저, 닫기·취소가 마지막)를 씁니다. 창 전체를 쓰는 미리보기와 저장 전 확인만 자기 머리말을 두고 배경은 같은 `Card`를 씁니다. 메뉴는 `FlatMenu`·`FlatMenuItem`입니다.
- **붉은 빛**: `Glow`는 시작 화면의 빛과 같은 감쇠(`(1 − t)^2.2`)를 작은 캔버스에 한 번 그려 늘려 씁니다. 빛은 항목의 가장자리에서 정확히 0이 되어 직선으로 끊기지 않습니다. 창 배경, 로고 뒤, `Card { glow: … }`(대화상자·선택 막대·알림)에 쓰며, 창의 빛은 저장 화면에서 저장이 진행 중이고 창이 활성일 때만 3.4초 주기로 밝기가 바뀝니다(`lightBreathing`). 그 밖에는 움직이지 않습니다.
- **갤러리 위쪽**: 첫 줄(`gallerySearchRow`)은 검색·정렬·종류·크기, 둘째 줄(`galleryFilterRow`)은 줄바꿈하는 필터 칩(`galleryFilterBar`, `WrapRow`)과 오른쪽의 미리보기·새로고침·여러 개 선택입니다. 날짜 칩(`galleryFilterToggle`)은 범위를 펼치기만 하고, 날짜가 걸려 있을 때만 켜진 색이 됩니다. 상태 줄(`galleryStatusLine`)은 불러오기 오류, 잠깐 뜨는 안내, 그리고 보관함 작업과 파일 관리 가운데 **글이 마지막으로 바뀐 쪽**을 보여 줍니다(`statusSource`). 이전 결과가 지금 진행 중인 일을 가리지 않게 하려는 것입니다. 선택 중 동작은 그리드 아래의 `gallerySelectionBar`에 있습니다.
- **확인 방법**: `tests/test_qt_look_qml.py`가 실제 창에서 화면마다 강조 버튼이 하나인지, 통계·단축키가 한 번에 열리는지, 선택을 끝내는 컨트롤이 하나인지, 풍선말이 상태를 따라가는지, 설정이 고급을 펼친 채 스크롤 없이 들어오는지를 검사합니다. `--shots 폴더`를 주고 `QT_QPA_PLATFORM` 없이 실행하면 실제 Windows 창의 화면을 단계마다 저장합니다.

### 기능을 바꿀 때 함께 볼 것

새 기능이나 변경이 기존 기능의 전제를 바꾸는지 아래 짝을 확인하고, 바뀌면 같은 릴리즈에서 함께 고칩니다.

- 목록에서 항목이 빠지거나 순서가 바뀌는 변경 ↔ 제자리 삭제(`removeDeleted`), 다음 페이지 커서, 미리보기 이전·다음, 여러 개 선택.
- 사진의 분류·태그·중복 여부를 바꾸는 작업 ↔ 통계 창, AI 분류 메뉴의 개수, 중복 배지, 열려 있는 미리보기의 표시.
- 저장 엔진이 미디어를 건너뛰거나 실패하는 경로 ↔ 저장 못 한 미디어 목록과 그 미리보기, 실행 기록의 개수, 전체 확인에서의 재방문.
- 새 화면 요소(목록·팝업·메뉴) ↔ 휠 처리기, 글자 단축키 차단(`modalOpen`·`listEngaged`·`menuOpen`), 앱을 닫을 때 닫는 창 목록, 단축키 안내.
- 새 화면이나 대화상자 ↔ `Theme` 값만 쓰는지, `FlatDialog` 틀과 `DialogButtons`, 강조 버튼이 하나인지, 풍선말은 `tip`인지(`test_qt_theme`, `test_qt_look_qml`).
- 창 상태를 바꾸는 코드(최대화·복원·최소화·전체 화면) ↔ 닫을 때 기억하는 보통 크기·위치(`normalPlace`, `lastMaximized`), 미리보기와 저장 전 확인창의 창 최대화 버튼.
- QML로 넘기는 값의 자료형과 설정 키 ↔ 이전 버전이 읽어도 깨지지 않는지, 손상된 값의 기본값 복구.
- 보였다 숨는 버튼(중복 보기의 줄과 카드, 진행 중에만 나오는 ‘중단’, 대화상자를 여는 제목 줄 버튼) ↔ `focusPolicy: Qt.TabFocus`. 마우스 클릭이 키 포커스를 가져가면 버튼이 숨은 뒤에도 Space가 그 버튼을 누릅니다(1.10.8). 숨는 보기의 키 처리(`Keys.enabled`, `keyNavigationEnabled`)도 함께 끕니다.
- 격자의 강조(`currentIndex`)를 지우는 곳 ↔ 보관함의 열린 사진(`forgetOpened`). 한쪽만 지우면 다음 묶음을 불러올 때 강조와 스크롤 위치가 돌아옵니다.
- 저장 폴더 위치를 다루는 변경 ↔ 옮긴 폴더를 새 위치로 고르는 경로(`storage.adopt_moved_folder`, `HistoryStore.adopt_moved_root`)와 예전 폴더가 남아 있는 경로(`migrate_records`), 한 파일의 두 기록이 같은 경로를 가리키는 모양(`tests/test_moved_folder.py`).

저장 화면의 카드가 창을 키울 때는 창이 있는 화면의 작업 영역 높이에서 48을 뺀 높이까지(`screenHeightLimit`), 그리고 창의 위쪽에서 그 작업 영역의 아래끝까지만 키웁니다(`saveGrowLimit`; 창은 움직이지 않습니다). 카드가 사라질 때 돌려주는 높이에는 아래끝 제한을 걸지 않습니다. QML은 화면의 작업 영역을 모르므로 컨트롤러에 묻습니다(`screenFreeArea()` → `ApplicationController.screenArea`; 답이 없으면 그 화면 전체). 1.10.1까지는 이 값을 QML의 화면 정보에서 읽으려 했는데 그런 값이 없어, 모든 모니터를 합친 데스크톱 높이가 한도였습니다. 검사는 `tests/test_qt_window_memory_qml.py`의 카드 장면입니다. 앱 창의 크기·위치는 닫을 때 `ApplicationController.rememberWindow`가 설정 파일의 `window`에 적고, 다음 시작에 `window_geometry`가 읽어 `qt_app._place_window`가 연결된 화면에 맞춥니다. 넘기는 숫자는 언제나 보통 창의 크기·위치입니다. 최대화한 창은 화면 영역을, 최대화한 뒤 최소화한 창은 최대화 때의 영역을 알려 주므로, `MainWindow.qml`은 보통 창으로 250ms 머문 크기·위치를 `normalPlace`에 따로 둡니다. 사람이 최대화하면 Windows는 새 크기를 상태보다 먼저 보내므로, 바뀔 때마다 바로 적으면 최대화 영역이 보통 크기로 남습니다(Windows 11, Qt 6.10.3에서 확인). 최소화한 창의 최대화 여부는 최소화 직전 상태(`lastMaximized`)로 정합니다. 저장 화면의 카드 때문에 커진 높이 대신 그 전 높이(`ownHeight()`)를 적습니다. 최대화로 열리는 창은 기억된 자리가 연결된 화면에 있을 때, `_place_window`가 최대화하기 전에 그 보통 크기·위치를 `normalPlace`에 넣어 줍니다(연결되지 않은 모니터의 자리는 넘기지 않아, 최대화한 채 닫으면 그 자리가 남습니다). 최대화한 채 다른 모니터로 옮긴 창은 닫을 때 보통 자리의 가운데가 그 모니터에 있는지 보고, 아니면 그 크기를 처음 실행 때처럼 줄여 그 모니터의 작업 영역 가운데에 둡니다. QML은 화면의 작업 영역을 모르므로 이 계산은 컨트롤러가 합니다(`normalPlaceOnScreen`, `qt_app._onto_screen`). 그래도 쓸 숫자가 없으면 크기 0을 보내고, 시작 때 읽은 크기·위치가 그대로 남습니다. 검사는 `tests/test_window_memory.py`, `tests/test_qt_window_memory_qml.py`, `tests/test_window_placement.py`입니다.

미리보기·저장 전 확인창은 부모 오버레이에서 24px 여백을 남기고 확장합니다. 헤더의 창 최대화·복원은 호스트 앱 창을 제어합니다. 갤러리 본문은 기본으로 접고 필요할 때 펼치며, 이미지 비율과 미디어 해제·저장 승인 순서는 유지합니다.

휠·버튼 확대/축소, 드래그 이동, 화면 맞춤과 지원하는 정지 사진의 원본 배율을 제공합니다. 이전·다음은 현재 검색·정렬 순서를 따르고 끝에서 순환하지 않습니다. 입력란의 방향키를 가로채지 않으며 새 파일·닫기·숨김에서 확대·이동을 초기화합니다. 저장 화면의 자세히 보기는 최근 실제 저장 파일의 첫 프레임·작성자·본문·게시 시각·원문을 표시합니다. 숨겨진 동안 디코딩하지 않고 현재 요청 하나와 가장 최근 대기 하나만 유지하며 추가 X 요청을 보내지 않습니다.

## 단일 EXE와 실행기

릴리스는 `LuvBox.exe` 하나입니다. 구성은 `실행기 프로그램 + 앱 폴더의 ZIP + 84바이트 꼬리표`이고, 꼬리표(`luvbox/launcher.py`의 `FOOTER`)에 ZIP의 위치·길이·SHA-256과 버전이 있습니다. 실행기(`tools/launcher/Launcher.cs`)는 Windows에 들어 있는 C# 컴파일러(`Framework64\v4.0.30319\csc.exe`, C# 5)로 빌드하므로 그 문법만 쓰고, 실행에는 Windows 10·11의 .NET Framework 4.x를 씁니다. PyInstaller의 한 파일 방식은 실행할 때마다 266MB를 임시 폴더에 다시 풀어 시작이 4.4초에서 8.8초로 늘어 쓰지 않습니다.

- **시작**: 꼬리표의 해시와 `%LOCALAPPDATA%\LuvBox\app\<버전>\.luvbox-app`에 적힌 해시가 같고 그 폴더에 `LuvBox.exe`가 있으면 바로 실행합니다. 이때는 ZIP을 읽거나 해시하지 않습니다. 아니면 ZIP의 SHA-256을 확인하고 `app\.new-…` 임시 폴더에 푼 뒤 폴더 이름을 `<버전>`으로 바꿉니다. 확인부터 풀기까지 같은 파일 핸들을 쓰기 금지로 열어 둡니다. 풀기는 최대 4개 스레드로 합니다.
- **동시 실행**: `app\.lock`을 독점으로 열어 한 번만 풉니다. 기다린 쪽은 끝난 결과를 그대로 씁니다.
- **경로와 링크**: ZIP 항목 이름은 상위 폴더(`..`)·절대 경로·드라이브·`:`·역슬래시·예약 이름·끝의 점과 공백을 거부하고, 풀 위치가 임시 폴더 안인지 다시 확인합니다. `LuvBox`, `app`, 버전 폴더가 링크(junction 등)면 중단합니다. `tools/build_launcher.py`도 묶기 전에 같은 규칙과 링크·hardlink를 검사하고, 앱 안의 가장 긴 상대 경로를 140자로 제한합니다(Windows의 260자 한도).
- **정리**: 새 버전을 풀고 나면 지금 버전과 바로 이전 버전만 남깁니다. 실행기가 남긴 표시(`.luvbox-app`)가 있는 버전 폴더만 지우며, 실행 중인 버전은 폴더 이름을 바꿀 수 없어 그대로 남습니다.
- **인자와 종료 코드**: 인자가 없으면 시작 화면을 보이고, 앱 창이 처음 그려졌다는 신호(`LUVBOX_READY_EVENT` 이름의 이벤트)를 받으면 끝납니다. 앱이 신호 없이 스스로 끝나면 그 종료 코드를 돌려줍니다. Windows는 끝나는 중인 프로세스를 목록에서 먼저 뺄 수 있어, 그 사이에 창 핸들을 물으면 예외가 납니다. 1.10.2까지는 이것을 시작 실패(75)로 알렸고, 지금은 다음 차례에 신호나 종료 코드를 읽습니다(`tests/test_launcher.py`가 화면 없이 대기 부분만 60번 불러 확인). 인자가 있으면(`--run-saved`, `--self-test`, `--download-smoke`, `--qt-smoke` 등) 화면 없이 명령줄을 고치지 않고 넘기고 앱의 종료 코드를 돌려줍니다. 실행기 자신의 실패는 70~77입니다(70 앱 없음, 71 손상, 72 풀기 실패, 73 링크된 폴더, 74 다른 실행기를 기다리다 시간 초과, 75 시작 실패, 76 같은 버전 실행 중, 77 풀기 직전에 `LuvBox.exe`가 다른 버전으로 바뀜). 실행기는 자기 파일을 확인할 때 연 핸들 하나로 끝까지 풀고, 그 뒤로는 `LuvBox.exe`를 이름으로 다시 열지 않습니다. 안내 창은 일반 실행과 예약 실행에서만 띄웁니다.
- **예약 작업이 등록하는 경로**: 앱은 실행기 경로를 `LUVBOX_LAUNCHER` 환경 변수로 받고(`launcher.launcher_path()`), 자동 저장 예약은 이 경로와 `--run-saved`를 등록합니다(`scheduled.launch_parts`). `sys.executable`은 버전마다 바뀌는 풀린 사본이고, 실행기 경로는 업데이트가 같은 자리에서 파일만 바꾸므로 그대로입니다. 저장 worker는 지금처럼 `sys.executable`(풀린 사본)을 직접 실행합니다. 풀린 사본을 실행기 없이 직접 실행하면 이전처럼 `sys.executable`을 씁니다.
- **작업 표시줄**: 창을 고정하면 실행기가 고정되도록 창에 다시 시작 명령을 적어 둡니다(`launcher.mark_window`). 실행기와 앱은 같은 AppUserModelID를 써서 한 단추로 묶입니다.
- **검사할 때**: 실행기는 `LOCALAPPDATA` 환경 변수를 먼저 보므로 임시 폴더로 바꿔 실행합니다. `LUVBOX_LAUNCHER_SILENT=1`은 안내 창 없이 종료 코드만 돌려줍니다. `tests/test_launcher.py`가 실제 실행기를 컴파일해 작은 대역 앱으로 첫 실행 풀기·재실행·손상 거부·인자와 종료 코드·동시 실행·이전 버전 정리·링크 거부를 끝까지 실행합니다.

### 시작 화면과 문구

시작 화면의 그림 세 장은 `tools/draw_splash.py`가 그리고(`assets/splash/`), 문구와 위치는 `tools/launcher/splash.ini` 한 곳에 있습니다. 실행기는 그림 세 장을 한 번 겹치고 문구 한 줄과 버전만 직접 그린 뒤, 카드 전체를 나타나고 사라지게만 합니다. 카드 위에서 움직이는 것은 없습니다. 그 한 줄은 시작 화면이 뜰 때 한 번 정하고 앱 창이 뜰 때까지 바꾸지 않습니다. 이 버전이 아직 풀리지 않았고 그보다 이전 버전 폴더가 있으면 “새 버전으로 업데이트하는 중”, 그 밖에는(처음 실행 포함) “보관함을 여는 중”입니다. 1.10.3에서 진행 막대, 번갈아 나오는 문구, 붉은 빛의 숨쉬기를 빼고 카드를 560×320에서 420×240으로 줄였습니다. 문구는 지금 일어나는 일을 한 줄로 말하고, 덧붙이는 말은 짧은 해요체로 씁니다. 앱 안의 빈 화면과 불러오는 화면도 같은 말투입니다(“아직 사진이 없어요 · 저장 화면에서 좋아요를 담아 보세요”). 오류·확인·진행 안내는 기존처럼 원인과 할 일을 분명히 적습니다.

## 업데이트

`luvbox/updater.py`가 GitHub의 최신 릴리스 설명을 읽어 버전을 숫자로 비교하고, 사람이 **업데이트**를 누를 때만 `LuvBox.exe`와 `SHA256-<버전>.txt`를 받습니다. 1.10.4부터 누를 때 최신 릴리스 설명을 한 번 더 읽어(`UpdateController._check`) 그 사이 나온 새 버전을 받고, 받으려던 릴리스의 체크섬 파일이 404·410이면 `UpdateError("gone")`(“받으려던 버전이 릴리스에서 내려졌어요…”)로 기억해 둔 버전을 지우고 다시 확인합니다. 다시 읽기가 실패하면(오프라인·요청 제한) 기억해 둔 버전을 받습니다. **나중에** 뒤에도 설정의 **지금 확인**이 새 버전을 찾으면 알림이 다시 나옵니다. 체크섬 파일의 서명을 먼저 확인하고(아래 ‘릴리스 서명’), 받은 파일의 SHA-256이 체크섬 파일의 `LuvBox.exe` 줄과 같고 파일 꼬리표의 버전이 그 릴리스와 같을 때만 실행기 자리에 둡니다. 교체는 실행기와 같은 폴더에 복사 → 기존 파일을 `LuvBox.exe.old`로 이름 변경 → 새 파일을 제자리로 이름 변경이며, 마지막 단계가 실패하면 되돌립니다. 남은 `.old`는 다음 시작 때 실행기가 지웁니다. 실행 중인 앱은 자기 버전 폴더에서 돌고 있어 영향을 받지 않고, 다시 시작하면 새 실행기가 새 버전을 풀어 실행합니다.

- 자동 확인은 패키지된 앱에서만, 시작할 때마다 한 번, 그리고 켜져 있는 동안(트레이 포함) 마지막 확인에서 6시간(`updater.CHECK_INTERVAL`)이 지나면 다시 합니다(`UpdateController._recheck_if_due`, 10분마다 확인 시점을 봅니다). 소스 실행과 시작 검사, 테스트는 스스로 GitHub에 접속하지 않습니다.
- 요청에는 고정 User-Agent(`LuvBox-Updater`)와 Accept만 넣습니다. 받는 주소는 버전에서 직접 만들고, 리다이렉트는 HTTPS의 `github.com`·`*.githubusercontent.com`만 따릅니다.
- 릴리스에 `LuvBox.exe`나 체크섬 파일이 없으면 받기 대신 릴리스 페이지를 열게 안내합니다. 실행기 없이 실행한 경우도 같습니다.
- 알림의 변경 사항은 릴리스 설명에서 가져옵니다. 제목에 ‘변경’이 들어간 항목(‘주요 변경 사항’) 아래의 맨 위 목록을 최대 8줄까지 보여 주므로 릴리스 설명은 이 형식을 유지합니다.
- **릴리스 첨부 이름과 체크섬 형식은 설치된 버전과의 약속입니다.** `LuvBox.exe`, `SHA256-<버전>.txt`(`<소문자 64자리 해시><공백 두 칸><파일 이름>` 줄), `LuvBox-<버전>-source-licenses.zip`을 `updater.release_assets`·`format_checksums`가 정하고 패키징이 그대로 쓰며, `tests/test_release_contract.py`가 글자 그대로 고정합니다. 바꾸면 이미 설치된 버전이 다음 릴리스를 받지 못합니다.
- **릴리스 서명**(1.9.2부터): 체크섬 파일의 셋째 줄 `# luvbox-signature v1 <키 이름 16자> <base64>`는 `LuvBox release <버전>` 한 줄과 체크섬 줄들(앱이 읽는 그대로)에 대한 RSA PKCS#1 v1.5 SHA-256 서명입니다. `luvbox/release_signature.py`가 형식과 믿는 공개 키(`RELEASE_KEYS`)를 갖고, 확인은 정수 연산뿐이라 추가 패키지가 없습니다. 앱은 서명이 믿는 키의 것이고 이 버전·이 줄들에 대한 것일 때만 프로그램을 받습니다. 1.8.0~1.9.1은 이 줄을 행으로 보지 않아 그대로 동작합니다.
- **서명 키**: 개인 키는 관리자 Windows 계정의 키 저장소(CNG)에 `LuvBoxReleaseSigning`이라는 이름으로만 있고, `tools/release_key.ps1`은 만들기·공개 부분 읽기·서명만 하며 개인 키를 파일이나 화면으로 내보내지 않습니다. 저장소·로그·배포 파일에 넣지 않습니다. `build.ps1`은 시작할 때와 패키징할 때 이 키가 있고 `RELEASE_KEYS`에 든 키인지, 실제로 서명되는지 확인하며(`tools/release_key.py --check`), 아니면 멈춥니다. 서명 없는 릴리스는 설치된 버전이 받지 않기 때문입니다.
- **키를 잃거나 바꿀 때**: 설치된 버전은 자기에게 들어 있는 공개 키만 믿습니다. 새 키는 `RELEASE_KEYS`에 더해 **이전 키로 서명한 릴리스로 먼저 배포**하고, 그다음 릴리스부터 새 키로 서명합니다. 이전 키를 이미 잃었다면 그 뒤 버전은 앱 안 업데이트가 멈추고 릴리스 페이지에서 한 번 직접 받아야 합니다. `RELEASE_KEYS`에서 키를 빼거나 바꾸지 않습니다(`tests/test_release_contract.py`가 고정).
- **키 백업과 복원**: `tools/release_key_backup.ps1 -Export <파일>`이 개인 키를 암호로 잠근 PKCS#8 파일로 내보내고, 곧바로 되읽어 파일과 암호가 맞는지 확인합니다. 릴리스 키의 암호는 콘솔에서만 받으므로(12자 이상, 두 번) 사람 없이 실행할 수 없고, 프로젝트 폴더 안이나 이미 있는 파일에는 쓰지 않습니다. `-Verify <파일>`은 백업이 그 암호로 열리는지와 어느 키인지 알려 주고, `-Import <파일>`은 새 PC나 Windows 재설치 뒤에 키 저장소로 되돌립니다(같은 이름의 키가 있으면 거부). 복원한 뒤 `python tools\release_key.py --check`로 앱이 믿는 키인지 확인합니다. 백업 파일과 암호를 함께 가진 사람은 릴리스에 서명할 수 있으니 둘을 서로 다른 곳에 두고, 저장소·릴리스·로그에 넣지 않습니다. 암호화는 Windows가 저장된 키에 제공하는 PKCS#12 방식(3키 3DES, 20만 회 반복)이라 암호가 약하면 파일도 약합니다.

## 데이터와 인증 호환성

설정·암호화 세션·기록·백업·미리보기는 `%LOCALAPPDATA%\LuvBox`에 있습니다. 1.10.4는 설정 파일·기록 DB의 표 구조·릴리스 형식을 바꾸지 않습니다. ‘저장 못 한 미디어’ 기록부 `unsaved.sqlite3`에 `refused` 표(미디어마다 서버가 거부해 저장을 멈춘 횟수, 4xx 중 404·416·429 밖의 것만)를 더하며, 이전 버전은 이 표를 읽지도 지우지도 않습니다. 그래서 이전 버전에서 저장했거나 목록에서 지운 미디어의 횟수는 남아 있다가 1.10.4가 다음에 기록부를 쓸 때 지워지며, 그 저장에서 같은 미디어가 다시 목록에 오르면 남은 횟수에 이어서 셉니다. 기록 DB에서는 `catalog_meta`의 `review_pending`에 ‘제외 해제’한 미디어(파일이 없는 것)가 더해지고, 저장을 시작할 때 제자리에 돌아온 파일의 기록을 다시 연결하고(`path` 복원, `_restore_known_paths`), 휴지통에서 되살린 파일의 ‘다시 받지 않음’을 풉니다(`missing_choices.ignored=0`, `_release_restored_choices`). 저장 중이든 시작 때든 한 기록이 파일을 찾으면, 같은 미디어의 다른 폴더 구성 기록 가운데 현재 미디어 폴더 안의 지금 없는 자리를 가리키는 것은 `path=''`·`last_path`·`missing_since`로 숨기고(`_leave_moved_records`), 즐겨찾기·직접 붙인 태그·가르친 분류를 파일을 가진 기록으로 복사합니다(가르친 분류가 옮겨지면 그 기록의 AI 태그는 지웁니다). 모두 있던 표와 칸만 씁니다. 1.10.3은 설정 파일·기록 DB·릴리스 형식을 바꾸지 않습니다(시작 화면과, 앱이 스스로 끝날 때 실행기가 기다리는 방식만 바꿉니다). 1.10.2는 설정 파일·기록 DB·릴리스 형식을 바꾸지 않습니다. 1.10.1은 설정 파일·기록 DB·릴리스 형식을 바꾸지 않습니다. 창 값(`window`)도 같은 모양이며, 최대화한 채 닫을 때 그 전의 보통 크기·위치를 적는 것만 다릅니다. 1.10.0은 설정 파일·기록 DB·릴리스 형식을 바꾸지 않습니다. 1.9.9는 기록 DB의 표 구조·설정 파일·릴리스 형식을 바꾸지 않습니다. 사진별 ‘중복 아님’은 `catalog_meta`의 `duplicate_distinct_photos` 한 줄(뺀 사진과 그때의 묶음 전체를 적은 JSON)이고, 뺀 사진은 묶음 표시와 같이 묶음 번호의 음수를 지닙니다. 1.9.5~1.9.8은 이 줄을 읽지도 고쳐 쓰지도 않습니다. 그 버전에서 중복 검사를 다시 하거나 표시를 초기화하면 뺀 사진이 묶음에 다시 보이지만 줄은 남아, 1.9.9가 다음 검사에서 다시 적용합니다. 1.9.8은 설정 파일·기록 DB·릴리스 형식을 바꾸지 않습니다(모듈을 불러오는 시점만 바꿉니다). 1.9.7은 설정 파일·기록 DB·미리보기 캐시·릴리스 형식을 바꾸지 않습니다(화면과 목록을 읽는 방식만 바꿉니다). 1.9.6은 설정 파일·기록 DB·릴리스 형식을 바꾸지 않습니다(‘갤러리에서 빼기’는 휴지통 이동과 같은 기존 칸을 씁니다: `media.path`를 비우고 `last_path`·`missing_since`를 채우며 `missing_choices.ignored=1`). 1.9.5는 기록 DB의 표 구조와 릴리스 형식을 바꾸지 않습니다. ‘중복 아님’ 표시는 `catalog_meta`의 `duplicate_distinct` 한 줄(파일 식별자 묶음의 JSON)이고, 표시된 파일의 `image_hashes.cluster_id`는 그 묶음 번호의 음수입니다. 1.9.4까지는 번호가 0보다 큰 것만 묶음으로 읽으므로 그 파일을 중복으로 보이지 않고, 메모 줄은 읽지 않고 둡니다(이전 버전에서 중복 검사를 다시 하면 음수 번호는 지워지지만 메모 줄은 남아, 1.9.5가 다음 검사에서 다시 적용합니다). 설정 파일에는 `auto_classify`(기본 `true`)가 늘었습니다. 1.9.4는 설정 파일·기록 DB·릴리스 형식을 바꾸지 않습니다(한 파일의 기록이 여러 개여도 지우거나 합치지 않고, 읽을 때 하나로 다룹니다). 1.9.3은 설정 파일·기록 DB·릴리스 형식을 바꾸지 않습니다. 1.9.2는 설정 파일·기록 DB를 바꾸지 않고 체크섬 파일에 서명 한 줄을 더합니다(이전 버전은 건너뜁니다). 1.9.1은 설정 파일·기록 DB·릴리스 첨부 형식을 바꾸지 않으며, 시작할 때 `updates`에 10분 넘게 남아 있던 받다 만 파일을 지웁니다. 1.9.0은 화면만 바꾸며 설정 파일·기록 DB·릴리스 첨부 형식을 바꾸지 않습니다. 1.8.0은 설정 파일에 업데이트 확인 값(`update_check`, `update_checked_at`, `update_found`)을 더하고, 같은 폴더 아래에 `app`(실행기가 풀어 둔 앱)과 `updates`(받는 중인 파일)를 씁니다. 기록 DB는 바꾸지 않으며 이전 버전은 이 값을 무시합니다. 이전 이름(XlikeSaver)의 데이터 폴더가 남아 있고 LuvBox 폴더가 없거나 비어 있으면 실행기가 `app`을 만들기 전에 앱과 같은 방식으로 폴더 이름을 바꿉니다. 그러지 않으면 앱이 두 폴더가 모두 쓰이는 것으로 보고 멈춥니다. 1.7.0은 설정 파일에 창 크기·위치(`window`)를, 기록 DB의 `catalog_meta`에 중복 묶음 방식(`duplicate_rule`) 한 줄을 더합니다. 표 구조는 바꾸지 않으며 이전 버전은 두 값을 무시합니다. 1.6.9·1.6.10은 설정 파일에 갤러리 썸네일 크기(`gallery_density`, 0·1·2)만 더하며 기록 DB 구조는 바꾸지 않습니다. 이전 버전은 이 값을 무시하고 보존합니다. 미디어 저장 폴더의 `.luvbox` 사본과 이전 파일명·archive·암호화 형식·예약 이름을 계속 인식합니다. UI 변경을 이유로 기존 파일·DB·계정을 초기화하지 않습니다. 폴더 이전의 명시적 승인 경로를 보존하고, 다른 PC의 기록 사본이 주장하는 외부 경로에 관리 권한을 부여하지 않습니다.

**기록 주고받기**(휴대폰판과 함께, `luvbox/record_share.py`·`luvbox/record_share_rules.py`): ‘기록 내보내기’는 저장 폴더에 `LuvBox 기록 (<기기 종류>, @<계정>).luvrec`를 씁니다. zip 안에는 `manifest.json`(`format` 1, 기기 종류·기기 ID·계정·폴더 구성·저장 폴더·위치 표기 `path_style`·만든 때)과 기록 DB, 세 받은 목록의 사본이 들어 있습니다. 이 기기에서만 쓰는 표(`THIS_DEVICE_ONLY`: `image_hashes`·`ai_embeddings`·`ai_unreadable`), 끝나지 않은 삭제, 주고받은 기억(`catalog_meta.record_share`)은 빼고 보냅니다. ‘기록 가져오기’와 저장 시작(`JobOptions.record_device`가 `"PC"`·`"휴대폰"`일 때, 좋아요를 읽기 전)은 상대 기기 종류가 만든 파일 가운데 기기마다 가장 새 것만 읽습니다(`merge_shared_records`). 정한 이름 밖의 항목·새 형식·손상, 그리고 합치다가 실패한 파일은 거절하고, 이름·크기·시각을 기억해 저장 시작에서는 같은 파일을 다시 알리지 않습니다. 쓰는 중이거나 지금 열 수 없는 파일(`OSError`, SQLite의 잠김·입출력 오류·공간 부족 등)은 기억하지 않고 다음 저장 때 다시 엽니다. 합치기는 여러 번 나눠 저장하므로, 시작 전에 기록 DB와 받은 목록의 사본을 떠 두고 중간에 실패하면 그 사본으로 되돌립니다(`_keep_copies`·`_put_back`). 기억은 기록 DB를 합칠 때 옮기지 않습니다. 다른 기기의 위치는 이렇게 다룹니다: 파일이 있는 기록의 위치는 이 기기 저장 폴더 기준으로 바꾸고(`repoint_path`), 지운 기록의 `last_path`와 삭제 이력의 위치는 보낸 기기의 표기 그대로 둡니다. 상대가 끝낸 삭제는 그 기기 기록에도 지운 것으로 남아 있을 때만, 그 뒤에 이 기기가 다시 저장하지 않은 같은 자리의 파일 기록에 적용합니다(`apply_incoming_deletions`). ‘다시 받지 않음’은 나중에 정한 쪽을 따르고 같은 때 다르면 받지 않는 쪽을 택합니다. 상대가 푼 것은 이 기기에 파일이 없고 상대가 그 뒤 다시 저장하지 않았을 때만 다시 받게 합니다(`settle_decisions`). ‘다음 저장에서 다시 받지 않기’를 끄고 지워서 생긴 결정은 지운 기기에서만 받은 목록 줄을 빼고(‘새 좋아요만’이 다시 찾게 하지는 않음), 다른 기기는 받은 목록에 줄을 남기거나 넣어 다시 받지 않습니다(`keep_out_of_downloads`). 합치기 전에 이 기기에 그 결정이 있었으면 이 기기가 지운 것으로 봅니다. 상대 기기의 실행 기록은 합쳐서 빠른 확인에 쓰지만 ‘지난 저장’ 목록에는 보이지 않습니다(`foreign_runs`). 저장 폴더의 `.luvbox` 사본 가운데 파일이 있는 기록의 위치가 다른 표기인 것은 합치지 않고 본 것으로만 적습니다(`_from_other_kind_of_device`). 휴대폰 기록은 보이는 기록 파일로만 들어옵니다. 시험: `tests/test_record_share.py`, `tests/test_record_share_rules.py`, `tests/test_record_share_save.py`, `tests/test_qt_record_share.py`, `tests/test_local_records.py`, 휴대폰 쪽을 흉내 내는 `tests/share_fixtures.py`.

계정은 브라우저 확장의 코드·계정 확인 후 승인하거나 토큰을 직접 입력해 연결합니다. 수동 토큰 보관은 X 인증 성공을 뜻하지 않습니다. 토큰·쿠키·브라우저 프로필·사용자 DB를 로그·Git·배포 파일에 넣지 않습니다. 계정 연결과 Qt 설정 변경은 Windows 경로별 mutex와 원자적 파일 교체로 보호합니다. 설정 읽기에 실패하면 변경 저장을 중단해 기존 파일을 보존합니다.

`BrowserSetupController`는 지원 브라우저 목록·선택을 UI 밖에서 읽고 선택 저장이 성공한 뒤 화면에 반영합니다. `connection_browser`에 Chrome·Edge·Firefox의 고정 ID만 보관하며 설치·X 열기·연결은 같은 브라우저 실행 도우미를 사용합니다. 선택한 제품의 일반 프로필은 브라우저가 정하므로 앱이 특정 프로필을 알아냈다고 표시하지 않습니다. Firefox에는 별도 확장 변형을 준비합니다.

확장 1.2.0(앱 1.10.4)은 1.1.0과 주고받는 형식이 같고, 승인 화면을 LuvBox와 같은 어두운 카드와 세 단계(코드 비교 → 계정 → 승인)로 바꾸고 아이콘(`icons/icon-16·32·48·128.png`, 앱 아이콘에서 `tools/package_browser_extension.py`가 그린 것과 바이트가 같아야 함)을 넣었습니다. 앱이 더 이상 기다리지 않을 때(취소·종료·시간 초과로 포트가 닫힘, `/session`·`/progress`의 연결 거부나 410, `/session`의 409·시간 초과) 확장은 `app_gone`으로 연결을 끝내고 "앱이 이 연결을 더 이상 기다리지 않습니다"를 보이며, 그 뒤로는 X 확인 탭을 열지 않습니다. 확장이 계정 확인을 마치고 확인 탭을 닫을 때 그 탭이 앞에 있었으면 승인 화면 탭을 다시 앞으로 가져오고, 확인 탭을 사람이 닫으면 25초를 기다리지 않고 `tab_closed`로 바로 알립니다. 확장 없이 남는 앱의 `/connect` 페이지도 같은 모양이며 인라인 스타일만 씁니다(정책이 그 밖의 것을 막음). `tests/browser_extension_real_check.js`는 설치된 Chrome·Edge를 새 임시 프로필로 띄워 실제 확장을 DevTools 파이프(`--remote-debugging-pipe`, `Extensions.loadUnpacked`)로 불러오고, x.com 요청은 그 자리에서 합성 페이지로 답하며 127.0.0.1 밖의 이름은 풀지 않은 채 코드 비교부터 앱이 세션을 받을 때까지 진짜 클릭(isTrusted)으로 돌립니다(`InstalledBrowserExtensionTests`). 확장 1.1.0은 경로가 분리된 암호화 `/progress`로 허용된 연결 단계만 보냅니다. 요청 세대·취소 상태를 확인해 늦은 이전 작업의 진행 신호를 버리고, 실제 응답 전에는 확장 설치 성공으로 표시하지 않습니다. 약 8초 무응답 안내는 설치·프로필 확인을 돕는 표시이며 미설치 판정이 아닙니다. 이전 1.0.0 확장의 `/session` 형식은 보존합니다.

계정 상태는 로컬 보관(`saved`), 브라우저 확인(`browser_confirmed`), 인증된 Likes 목록의 정상 응답(`verified`), 명시적 인증 거부(`reconnect_required`)를 구분합니다. 통신·요청 제한·게시물 접근 실패로 계정을 지우지 않으며 수동 토큰 보관만으로 성공·자동 닫기를 발생시키지 않습니다. [로그인 연결](browser-login.md)에 상세 경계와 확장 없는 WebEngine 실험의 미검증 범위를 기록합니다.

새 파일명은 `작성자ID_게시물ID_번호.ext`이며 기존 파일을 자동으로 이름 변경하지 않습니다. 원본 링크·작성자·본문·숫자 계정 ID를 분리하고 타인이 기록한 메타데이터를 보존합니다. 새 Like 빠른 확인은 이미 저장된 파일이 연속되는 지점까지 확인하며, 이전 실행·옵션·병합 상태에 따라 전체 확인으로 전환합니다.

## 검사

```powershell
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe tools\check_build_inputs.py
.\.venv\Scripts\python.exe -m unittest discover -s tests
New-Item -ItemType Directory -Force '.test-output' | Out-Null
.\.venv\Scripts\python.exe entry.py --self-test '.test-output\source-selftest.json'
.\.venv\Scripts\python.exe entry.py --download-smoke '.test-output\download-smoke.json'
```

테스트와 자체 점검은 임시 앱 데이터·생성 미디어·합성 인증 정보를 사용합니다. `--self-test`는 Qt 시작·종료와 미디어·메타데이터·기록·worker를, `--download-smoke`는 실제 X 추출기의 SSL 초기화와 첫 요청 준비를 검사합니다. 후자는 DNS·접속·전송을 차단하므로 실제 X 요청을 보내지 않습니다. 통과 수·생략 이유·실제 서비스 검증 범위는 실행 결과와 검증 기록을 구분해 보고합니다.

모든 테스트 파일은 `luvbox`를 불러오기 전에 `from tests import app_data_isolation`을 먼저 불러옵니다(`tests/test_app_data_isolation.py`가 파일마다 확인합니다). 전체 실행에서는 한 파일만 불러와도 프로세스 전체가 격리되지만, 파일 하나만 따로 실행하면 그 파일이 직접 불러와야 합니다. 1.9.3까지는 그 줄이 없는 파일을 따로 돌리면 실제 `%LOCALAPPDATA%\LuvBox`에 테스트용 기록 폴더와 기록 줄이 생겼습니다. 격리 모듈은 그 뒤 앱 데이터 폴더가 실제 폴더로 돌아가면(환경 변수를 되돌리거나 지워도) 예외를 내고, 삼켜진 경우에도 프로세스를 오류로 끝냅니다. 테스트가 띄운 작업 프로세스는 부모가 정한 임시 폴더를 그대로 씁니다. 함수 안에서만 `luvbox`를 불러오고 스크립트로도 실행되는 장면 테스트는 `try: from tests import … except ModuleNotFoundError: import app_data_isolation` 꼴을 씁니다.

테스트가 도는 동안에는 파이썬의 순환 가비지 수집을 꺼 두고, 테스트 하나가 끝날 때마다 메인 스레드에서 한 번 돌립니다(`tests/app_data_isolation.py`가 `unittest.TestCase.run`을 감쌉니다). 수집은 메모리를 할당하던 스레드에서 돌기 때문에, 작업 스레드에서 돌면 끝난 테스트가 남긴 컨트롤러(서로 참조가 얽힌 Qt 객체)를 그 스레드에서 파괴합니다. 그러면 그 객체의 타이머가 이벤트 루프에 남아, 뒤의 다른 테스트가 이벤트를 처리하다 접근 위반으로 프로세스째 끝났습니다(1.9.6 작업 중 전체 실행에서 두 번, 네 모듈 조합으로 매번 재현). 어느 테스트에서 터지는지는 타이밍에 달려 있어, 작업 스레드가 하는 일이 조금만 늘어도 드러납니다. 앱은 컨트롤러 한 벌을 실행 내내 쓰고 종료할 때 직접 지우므로 이 경로에 들지 않습니다. 장면 스크립트(자식 프로세스)는 이 감싸기를 거치지 않습니다. Qt 컨트롤러를 만드는 테스트는 정리할 때 작업 스레드가 끝날 때까지 이벤트를 처리하며 기다립니다(`shutdown()`만 부르고 끝내지 않습니다).

Qt는 `LOCALAPPDATA`를 읽지 않습니다. 컴파일한 QML(`.qmlc`)을 두는 캐시 폴더를 Windows에 직접 물어보므로, `LOCALAPPDATA`만 바꾸면 그 캐시는 실제 폴더에 남습니다. 1.9.4까지는 테스트가 실제 `%LOCALAPPDATA%\Python\cache\qmlcache`에, 묶은 `LuvBox.exe`의 시작 점검이 실제 `%LOCALAPPDATA%\LuvBox\LuvBox\cache\qmlcache`에 캐시 파일을 썼습니다(기록·설정이 아닌 캐시입니다). 격리 모듈은 `QML_DISK_CACHE_PATH`를 임시 앱 데이터 폴더 안의 `qml-cache`로 정하고(앱 폴더 `LuvBox` 옆이며, 테스트가 띄운 자식 프로세스가 물려받아 함께 씁니다), `tools/check_qt_startup.py`는 점검 폴더 안의 `qml-cache`로 정합니다. 소스에서 `--qt-smoke`·`--self-test`를 직접 실행해 이 변수가 없을 때는 `qt_smoke.py`가 `QML_DISABLE_DISK_CACHE=1`로 캐시를 아예 쓰지 않습니다(`tests/test_qt_smoke_isolation.py`). Qt는 이 값을 프로세스가 처음 QML을 읽을 때 한 번만 읽으므로 그 전에 정해야 합니다. 격리 폴더로 앱이나 QML 창을 띄우는 스크립트는 `LOCALAPPDATA`와 함께 이 변수도 정합니다. 실제 폴더를 건드리지 않았는지 전후 목록으로 확인할 때는 `%LOCALAPPDATA%\LuvBox`뿐 아니라 `%LOCALAPPDATA%\Python\cache`도 함께 봅니다.

기록을 읽어 파일을 지우거나 묶거나 세는 기능(중복, 삭제, 통계, 복구, 폴더 구성)은 생성한 시험 데이터만으로 끝내지 않습니다. 실제 기록의 **사본**으로 모양을 먼저 보고(원본은 읽기만, `?mode=ro&immutable=1`로 열면 옆에 `-wal`/`-shm`을 남기지 않습니다), 경로만 바꾼 복제본에서 기능을 돌립니다. 기록 한 줄은 파일 하나가 아닙니다. 한 파일은 폴더 구성 방식마다 기록을 가질 수 있어(작성자별로 저장한 뒤 한 폴더로 옮기면 두 기록이 같은 경로를 가리킵니다) 사람이 보는 목록과 수는 `history.py`의 `_listed`·`_shadowed`로 파일 하나를 한 번만 셉니다. 파일을 "사본"으로 지우는 동작은 그 순간 내용이 같은 다른 실제 파일이 있는지 확인합니다(`deletion.kept_copy`). 1.10.4부터 "같은 내용"은 바이트가 같은(SHA-256) 파일뿐입니다. 화소 비교로 묶인 사진은 남는 파일과 바이트가 같지 않으면 그대로 둡니다.

장면 테스트에서 `QTest.keyClick`·`QTest.mouseClick`은 Qt가 그 입력을 처리하는 동안 파이썬 전역 잠금(GIL)을 놓지 않습니다(`processEvents`와 실제 이벤트 루프는 놓습니다). 그 사이 Qt의 이미지 스레드가 파이썬 썸네일 공급자를 부르려고 기다리면, 메인 스레드와 서로 기다리며 멈출 수 있습니다. 썸네일 크기를 바꾸는 키에서 새로 시작한 200회 중 9회 멈췄고, 키 이벤트를 `QCoreApplication.postEvent`로 넣고 `processEvents`로 전달하면 200회 중 0회였습니다. 썸네일이 한꺼번에 다시 요청되는 입력(크기 변경 등)은 `tests/test_qt_gallery_recycle_qml.py`의 `press_key`처럼 보냅니다. 앱은 실제 이벤트 루프로 입력을 받으므로 해당하지 않습니다.

갤러리의 `DragHandler`가 알려 주는 위치는 스크롤되는 내용 좌표입니다(스크롤 양이 이미 들어 있고, 포인터가 멈춘 채 스크롤되면 낡습니다). 보이는 영역 기준 위치는 `scenePosition`을 `gallery.mapFromItem(null, …)`으로 옮겨 구합니다. 끌어서 선택은 맨 위뿐 아니라 스크롤한 상태에서도 검사합니다(`tests/test_qt_gallery_usability_qml.py`).

미리보기의 사진·GIF·영상 전환은 실제 창에서도 확인합니다. 아래 명령은 `QT_QPA_PLATFORM`을 지정하지 않아 실제 Windows 창을 열고 전환마다 스크린샷을 저장합니다. 테스트가 쓰는 오프스크린 백엔드는 영상 픽셀을 그리지 않으므로 영상이 화면에 나오는지는 이 방법으로만 눈으로 확인할 수 있습니다.

```powershell
.\.venv\Scripts\python.exe tests\test_qt_preview_media_switch.py --scene --screenshots '.test-output\preview-shots'
```

## 빌드와 배포 자료

```powershell
.\build.ps1
```

`build.ps1`은 고정 입력·ExifTool·FFmpeg와 Qt 원본 소스·라이선스를 준비하고 PyInstaller 폴더형 앱(`build/app/LuvBox/`)을 만든 뒤, `tools/build_launcher.py`로 실행기를 컴파일해 그 폴더를 `build/single/LuvBox.exe` 하나로 묶습니다. Windows System32를 우선해 잘못된 ICU DLL 수집을 막습니다. 빌드 Python이 요구하는 선택적 SSL 보조 파일은 해당 정책을 보존한 채 동봉합니다.

Windows OpenSSL DLL은 빌드 Python의 `DLLs`에서 명시적으로 수집합니다. 패키징도 COLLECT의 원본 경로와 실제 번들 바이트를 대조하므로 PATH에 있는 다른 도구의 같은 이름 DLL이나 교체된 파일을 거부합니다.

묶은 `LuvBox.exe`를 실행기부터 시작하는 Qt 창·갤러리·미리보기·설정·연결창·종료 검사와 오프라인 저장 시작 검사를 모두 통과해야 배포 파일을 만듭니다. 두 검사는 `build/startup-check-<버전>` 폴더를 `LOCALAPPDATA`로 주어 실행하므로 개발자의 실제 LuvBox 데이터에는 풀지 않고, 둘째 검사는 첫째가 풀어 둔 사본을 다시 씁니다. 직접 패키징도 현재 버전과 그 `LuvBox.exe`의 SHA-256에 일치하고 실행기를 거쳤다고 적힌 두 검사 보고서를 요구하며, `LuvBox.exe` 안의 ZIP이 봉인한 앱 폴더와 파일 하나하나 같은지 대조합니다. 소스와 라이선스는 EXE에 넣지 않고 같은 릴리스의 ZIP으로 제공합니다. Qt DLL은 풀린 폴더에 따로 남아 교체할 수 있습니다. Qt와 미디어 구성요소의 버전별 원본 자료는 [Qt 소스 안내](../tools/qt/README.md), [FFmpeg 안내](../tools/ffmpeg/README.md)를 따릅니다. 검사 실패를 피하려고 입력 체크섬·TLS 검증·패키징 허용 목록을 완화하지 않습니다.

앱이 읽지 않는 구성요소는 의도적으로 싣지 않습니다. Qt 번역 파일은 `tools\pyinstaller\hook-PySide6.py`가, Pillow의 AVIF 디코더는 `--exclude-module PIL._avif`가, ExifTool의 HTML 설명서 폴더는 `tools\exiftool\download.py`가 뺍니다(앱은 번역기를 설치하지 않고 모든 이미지 열기가 형식을 직접 지정합니다). 패키징은 번역 파일이 다시 수집되면 거부합니다. ExifTool의 `t` 폴더는 이 프로젝트의 시험이 실제 MP4/MOV 샘플(`t/images/QuickTime.mov`)로 읽으므로 남깁니다. 구성을 바꾼 뒤에는 전체 시험과 실제 EXE의 `--self-test`로 메타데이터·미디어 기능을 다시 확인합니다.

산출물은 `release/LuvBox.exe`, `release/SHA256-1.14.2.txt`, `release/LuvBox-1.14.2-source-licenses.zip`입니다. 이 세 파일을 그 이름 그대로 GitHub 릴리스에 올립니다. 빌드는 시작할 때, 직접 패키징은 실행할 때 README·사용 안내·개발 안내·변경 사항의 버전과 사용자 비노출 규칙을 확인하고, 다르면 멈춥니다(`tools/package_release.py --check-guides`의 `require_current_guides`·`require_user_facing_wording`, `AGENTS.md`, `tests/test_guide_versions.py`, `tests/test_user_wording_policy.py`). 빌드 단계의 격리 검사는 실제 X 인증·다운로드나 사용자 예약 변경을 대신하지 않습니다.

릴리스 커밋과 태그를 만들기 전에 `git fetch` 뒤 `origin/main`과 비교합니다. 원격에 새 커밋이 있으면 먼저 병합해 다시 검사·빌드하고, 브랜치 푸시가 성공한 뒤에만 태그를 올립니다(1.6.9는 태그를 먼저 올린 뒤 원격의 병합 커밋을 발견해 배포하지 않았습니다). 올린 뒤에는 `LuvBox.exe`를 다시 받아 해시를 대조하고 격리된 `LOCALAPPDATA`로 시작 검사를 한 번 더 합니다. 릴리스의 이전 버전은 앱 안의 업데이트로 이 릴리스를 받으므로, 첨부 이름을 바꾸거나 빼지 않습니다.

### 사용자가 읽는 글은 짧고 쉽게

README, `CHANGELOG.md`, GitHub 릴리스 설명은 개발자가 아닌 사용자가 읽습니다(2026-11-16 저장소 관리자 요청). 다음을 지킵니다.

- **README**: 무엇을 하는 앱인지, 받는 법, 쓰는 법, 업데이트, 자주 묻는 것, 문의만 둡니다. 화면별 세부 동작은 [사용 안내](사용안내.txt)에, 개발 내용은 이 문서에 적습니다.
- **`CHANGELOG.md`**: 버전마다 쉬운 말로 한 줄씩, 많아도 네 줄입니다. 사용자가 느끼는 변화만 적고 함수·파일 이름, 측정값, 검사 수, “DB 구조는 같습니다” 같은 문장은 넣지 않습니다. 기술적인 자세한 기록은 [자세한 변경 기록](changelog-detail.md)의 맨 위에 같은 버전 제목으로 적습니다.
- **릴리스 설명**: 한 줄 소개, `### 주요 변경 사항`(쉬운 말의 목록 네 줄 안팎, 앱의 업데이트 알림에 그대로 나옵니다), `### 받는 법` 순서로 사용자용 안내만 적습니다. 검증 결과·확인하지 못한 것·체크섬·개발자 메모는 릴리스 본문에 적지 않고 [검증 기록](verification.md)과 [자세한 변경 기록](changelog-detail.md)에 남깁니다.

`tools/build_snapshot.py`는 PyInstaller 직전 소스·QML·실행기 소스·배포 입력과 의존성 버전을 기록하고 빌드 후 EXE·실행 폴더 전체 파일의 상대 경로와 해시에 결합합니다. 패키징도 같은 기록을 검사하므로 소스·문서·의존성·번들 런타임이 바뀌면 다시 빌드합니다. 입력 기록과 시작 보고서는 `build/`, 생성 spec은 `build/spec/`에 두며 소스 최상위에 버전별 spec을 쌓지 않습니다. 프로젝트의 허용 소스 파일과 상위 폴더는 링크·junction·hardlink가 없어야 합니다.

저장 못 한 미디어는 메인 창의 세 번째 화면(`UnsavedReview.qml`, `currentScreen === 2`)입니다. `window.openUnsaved(view)`가 열고, 갤러리의 `galleryUnsavedButton`·설정의 버튼·저장 화면의 안내가 이를 부릅니다. 목록은 `RecordsController`의 세 보기(`unsaved`·`excluded`·`missing`)이고 `UnsavedModel`(`records.unsavedModel`)로 그립니다. 스크롤이 끝에 가까워지면 `loadMoreUnsaved()`가 다음 묶음(`_UNSAVED_PAGE`개)을 아래에 붙이고, 위의 타일과 선택은 그대로입니다. 빼기·해제 뒤와 `refresh()`는 불러온 데까지 다시 읽으며(`"through"`) 화면은 보던 자리를 지킵니다. 다른 목록으로 바꾸거나 화면을 다시 열면 목록을 먼저 비워 맨 위에서 시작합니다. 타일 선택은 갤러리와 같습니다: 누르기(`toggleUnsavedSelected`), Shift+클릭(`selectUnsavedRangeTo`), 끌기(`beginUnsavedBand`·`unsavedBandSelect`·`endUnsavedBand`), Ctrl+A(`selectUnsavedPage`), 한 번에 `MAX_PICKED`개까지이고 버튼은 `retrySelected`·`settleSelected`를 부릅니다. 미리보기 그림은 행에 싣지 않습니다. 행에는 `image://unsavedpreview/<타일>` 주소만 있고, `UnsavedPreviewProvider`가 타일이 보일 때 이 PC의 미리보기 캐시에서 읽습니다(`PreviewShelf`가 타일과 미디어를 잇고, 목록이 이름 붙인 타일에만 답합니다). QML 엔진을 만드는 곳은 `engine.addImageProvider(PREVIEW_PROVIDER, records.preview_provider())`를 해야 그림이 나오며, 넘긴 공급자는 엔진이 소유합니다(따로 붙잡아 두지 않습니다). ‘없어진 파일’은 `HistoryStore._lost_items`(갤러리가 보여 주는 기록 가운데 어느 폴더 구성에도 파일이 없는 미디어, 지금 디스크에서 확인)이고, 저장 폴더가 없으면 빈 목록입니다. `exclude_lost`는 그 순간에도 없는 미디어만, 현재 저장 폴더 안의 경로만 바꾸며 기록을 지우지 않습니다. 제외·해제 뒤에는 `catalogChanged`로 갤러리를 다시 읽습니다. 직접 제외 항목의 미리보기는 저장 엔진이 그 미디어를 지나칠 때 `keep_unsaved_preview`로 받습니다(`unsaved_previews` 옵션이 켜진 저장에서만, 실행당 `MAX_PER_RUN`장).

설정 › 고급은 단일 일일 예약 생성·시간 변경·해제, 모든 계정의 실행 기록, 저장 못 한 미디어 화면으로 가는 버튼을 제공하고, 갤러리는 작성자 드롭다운·달력 날짜 필터와 휴지통 이동을 제공합니다. 작성자·날짜 필터는 바꾸는 즉시 적용됩니다.

1.10.4부터 목록에 남긴 파일별 실패(404 등)는 저장을 오류로 만들지 않아(`PhotoJob.handle_url`이 그 파일 몫의 상태값 4를 되돌림) 다음 빠른 저장이 전처럼 멈출 수 있고, 서버가 거부한(4xx) 미디어는 저장을 멈춘 횟수를 `refused` 표에 세어 세 번 멈춘 뒤의 Like 저장부터(네 번째부터) 요청하지 않습니다(`REFUSED_LIMIT`; ‘다시 저장’은 요청하고, 저장하거나 목록에서 지우면 잊습니다). 5xx·시간 초과·끊김은 세지 않습니다. 미리보기 요청이 저장을 지키는 장치의 실패 상태를 남기면 `keep_unsaved_preview`가 되돌리고 그 저장의 미리보기만 멈춥니다. `unsaved.py`의 기록부(`%LOCALAPPDATA%\LuvBox\unsaved.sqlite3`)는 저장 엔진이 용량 제한·내려받기 실패·‘저장 안 함’ 선택을 만난 미디어를 계정·저장 폴더·미디어 식별자 단위로 한 줄씩 보관합니다. 계정별 저장 기록(카탈로그)의 스키마와 병합·복구 경로는 바꾸지 않으며, 같은 미디어를 다시 만나면 한 줄만 갱신하고 저장에 성공하면 지웁니다. 보관은 최대 500건입니다. 다시 저장은 기존 `JobOptions.targets` 경로(트윗마다 요청 1번)를 사용합니다. Windows 휴지통에서 원본을 직접 복원하는 UI와 확장 스토어 등록은 별도 기능 범위입니다. 확장 없는 WebEngine 로그인은 합성 실험 단계이며 제품 런타임에 포함하지 않습니다. 날짜별 검토 보고서는 현재 안내에 통합하고 원문은 Git 태그·기록에 보존합니다.
