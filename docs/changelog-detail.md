# 자세한 변경 기록 (개발용)

버전마다 무엇을 왜 바꿨는지 기술적으로 적는 기록입니다. 사용자가 읽는 짧은 요약은 [변경 사항](../CHANGELOG.md)에 따로 적습니다.

## 2.0.4 — 2026-12-24

- 갤러리 섬네일도 `PreserveAspectFit`으로 맞추고 즐겨찾기 필터를 갤러리 안에 배치했습니다. 사진, 별표, 선택 표시의 영역을 분리했습니다. 중복 사진의 구분과 비교 동작도 사진 바깥에 둡니다.
- 화면 배율이 섬네일 요청 크기에 두 번 적용되지 않게 했습니다. 보기 크기를 전환할 때 늦게 도착한 이전 요청이 현재 크기의 대기 작업을 대체하지 못하게 하고, 이미 진행 중인 직접 읽기도 표시 대상이 됐다면 완료를 알립니다.
- 설정·통계·예약·실행 기록·저장 결과·계정 연결은 공통 `WorkspacePage`와 되돌아가기 경로를 사용합니다. 입력을 마치기 전 Esc를 누르면 크기 제한을 이전 값으로 되돌립니다.
- 업데이트 확인, 받기, 오류 후 재시도, 준비 완료를 한 대화상자에서 처리합니다. 선택 목록이나 도움말이 열려 있거나 크기 제한을 입력 중일 때는 내용이 확정되거나 취소될 때까지 기다립니다. 받기 중 닫으면 설정에서 진행 상황을 다시 열 수 있습니다.
- 앱과 시작 화면의 그라데이션과 빛 효과를 제거하고 연결 페이지와 두 브라우저 확장 1.2.4의 그림자도 제거했습니다.
- 다운로드 엔진의 요청 헤더와 암호군을 분리해 설정하고, 인증서 확인과 최소 TLS 1.2 설정을 검사합니다. ExifTool 13.59의 테스트 전용 EXE.exe 표본을 제외해 패키징 중 사용하지 않는 라이브러리를 찾지 않습니다.
- Windows 링크 권한 오류만 테스트 생략 사유로 처리합니다. 설정 손상 검사 후에는 종료 신호를 확인하고 제어 객체를 해제합니다. 앱은 화면 엔진을 정리한 뒤 업데이트 작업자가 멈췄을 때만 제어 객체를 직접 해제합니다.

## 2.0.3 — 2026-12-24

- 자동 저장 창의 세로 스크롤 막대 공간을 14px로 고정했습니다. 폴더 이름이 줄바꿈되는 경계에서 스크롤 막대 표시와 본문 너비가 서로 바뀌며 배치가 반복되던 문제를 해결했습니다. 실제 창에서 높이와 시각 입력을 바꾸어 본문 너비를 비교합니다.
- 작은 창에서 예약 시각을 편집하면 입력칸과 아래 안내가 함께 보이도록 스크롤 위치를 조정합니다. 실제 자동 저장 창에 키보드로 잘못된 시각을 입력한 뒤, 안내가 배치된 시점에 두 항목이 모두 표시 영역 안에 있는지 검사합니다.
- [Pillow ImageMath 보안 검토](security-review.md#pillow-imagemath)에 따라 사용하지 않는 두 모듈을 빌드에서 명시적으로 제외했습니다. 빌드 봉인과 패키징 때 실행 파일 안의 모듈, 실행 폴더와 기본 라이브러리 ZIP을 검사합니다. 두 모듈 중 하나라도 포함되거나 필수 모듈 목록을 확인하지 못하면 중단합니다.
- 앱 소스와 미리보기·캐시·중복 비교의 모듈 사용 여부, 묶음에 제외 대상이 추가된 경우를 회귀 테스트로 확인합니다. 개발용 Pillow 고정 버전은 공식 수정판이 나오기 전까지 유지합니다.

## 2.0.2 — 2026-12-23

- 갤러리와 폴더 정리의 이동 개수, 확인창의 파일명, 실제 이동 목록에서 같은 기준으로 ‘비슷함’을 제외합니다. 같은 크기의 사본이 또 있더라도 별도 비교에서 승인한 사진만 보낼 수 있습니다. 다음 저장에서 제외하는 기록도 실제로 이동한 사진에만 남깁니다.
- 전체·묶음별 사본 선택과 사진 직접 선택을 구분합니다. 즐겨찾기 변경으로 목록을 다시 읽을 때 사본 자격을 잃은 자동 선택을 해제하고, 사용자가 직접 고른 ‘남김’ 사진은 이동 전에 개수를 안내합니다.
- 폴더 정리의 상단 도구에 키보드 초점을 따라가는 스크롤 영역을 적용했습니다. 작은 창에서 업데이트 안내를 펼쳐도 중복 사진 목록과 하단 선택 막대의 공간을 확보합니다.
- 사용자 홈 폴더를 줄여 쓰는 처리를 예약, 폴더 정리의 현재 위치·최근 목록·도움말·제거 확인에 적용했습니다. 연결 도움말은 설치 위치를 화면에서 숨기고 복사·열기 동작에는 원래 경로를 전달합니다.
- 저장 기록에 파일이 있는 장치, 파일 번호, 크기와 수정 시각을 함께 기록합니다. 폴더 구성 방식이 바뀌면 이전 저장 결과의 계정·보관함·게시물·첨부 범위를 유지하면서 같은 위치 또는 이동이 확인된 유일한 파일을 찾습니다. 이전 기록의 정보가 부족하면 추정으로 연결하지 않습니다. 직접 연결과 되돌리기, 기록 병합 때도 다른 파일의 정보를 이어받지 않습니다.

## 2.0.1 — 2026-12-23

- 갤러리에서 날짜 범위의 너비에 따라 다시 자신의 너비를 정하던 중첩 Flow를 없앴습니다. 바깥 줄에서만 줄을 바꾸고, 날짜 기준과 두 입력칸, 초기화 버튼을 함께 배치합니다. 지우기 버튼을 포함해 숫자 폭이 넓은 날짜도 보이도록 여백을 줄였습니다.
- 작은 창에서는 달력 여섯 주를 한 화면에 표시합니다. 창 크기, 필터 위치, 알림 높이, 도구 영역의 스크롤에 맞춰 달력을 다시 배치합니다. 방향키로 이동할 때 원래 날짜가 키보드 초점을 잃은 뒤에만 Tab 순서에서 빠지도록 했습니다.
- 업데이트 알림의 버튼과 본문을 창 크기에 맞추고, 사진 목록과 선택 막대의 공간이 부족하면 갤러리 상단만 스크롤합니다. 키보드 초점이 옮겨지면 해당 조작부를 표시합니다.
- 화면에 남아 있는 달력·미리보기·설정·기록 등의 아이콘이 테마 전환 시 즉시 다시 그려집니다.

## 2.0.0 — 2026-12-23

- 자동분류 모델·학습·태그 편집을 앱, 저장 작업, 예약 실행, 검색, 통계, 공유 및 배포 대상에서 걷어냈습니다. 이전 사용자가 작성한 정보는 원본 보관함에서 삭제하지 않습니다. 새 글은 원문만 기록하고 기존 `tweets.hashtags` 열은 쓸 수 있는 보관함을 열 때 트랜잭션으로 제거합니다. 검색어가 `#`으로 시작하면 원문만 대상으로 삼습니다.
- 시작 화면과 실행 아이콘, 브라우저 연결 확장 1.2.3의 화면에 같은 색을 적용했습니다. 공통 색상과 간격, 왼쪽 내비게이션, 좁은 창용 아이콘 메뉴, 테마 전환 및 사진 바로 가기 메뉴를 적용했습니다. 즐겨찾기 개수 조회는 보관함과 요청 순서를 확인합니다. 원문 검색 결과를 열면 일치하는 첫 구절을 표시합니다. 이전 버전에서 해시태그 하나로만 저장한 검색은 원문 검색으로 이어지고, 변환할 수 없는 조건은 다시 정하도록 안내합니다.
- 두 화면의 동일 파일 검사는 실제 크기를 먼저 비교합니다. 새 파일 중 크기가 유일하면 해시를 미루며 다음 검사에서 일치하는 파일이 생기면 읽습니다. 유사 검사에서는 기존의 픽셀·세부 비교를 유지합니다. 갤러리의 검사 규칙과 묶음은 한 번에 커밋하고 중단 시 롤백합니다.
- 불러온 사본의 용량을 표시하고 중복 화면의 묶음별 사본 선택, 일괄 선택, Ctrl+A와 Ctrl+I에서는 즐겨찾기를 제외합니다. 사진의 별표나 F 키로 즐겨찾기를 바꿀 수 있습니다.
- 유사 검사는 대표 사진과 직접 비교하고 다른 사본을 거쳐 묶음이 커지는 일을 막았습니다. 투명도도 축소본과 세부 검사에서 따로 비교합니다. 움직이는 사진은 전체 파일이 같아야 묶입니다. 휴지통으로 옮기기 전에도 남을 파일과 다시 비교합니다.

## 1.17.0 — 2026-12-22

- 실패·없어짐·제외·결과에서 재시도를 시작할 때 목록의 범위와 변경 시각 또는 결과 번호를 확인한다. 준비가 끝나면 계정과 출력 폴더 잠금 안에서 다시 비교한다. 대상이 소진되어도 전체 좋아요 탐색으로 넘어가지 않는다.
- `save_results`는 최근 20회의 집계와 그때 새로 저장한 사진의 식별자를 보관한다. 보관 기간을 넘긴 미처리 항목은 같은 보관함의 대기 목록으로 넘긴다. 중단된 시도의 중복을 없애고, 계정이 사용 중이면 완료 여부를 임의로 바꾸지 않는다. 표시할 때만 같은 폴더의 확인 결과를 한 번 공유한다.
- 갤러리는 실행별 사진 식별자를 읽기 전용 필터로 적용한다. 페이지 이동과 중복 사본 선택에도 같은 범위를 사용한다. 저장 시각으로 과거 결과를 추정하지 않는다.
- 직접 선택한 파일도 경로와 소유 기록, 파일 내용과 미리보기를 확인한다. 마지막 연결 직전과 직후의 관련 레코드만 메모리에 남기고, 경로나 태그 등이 바뀌었을 때 되돌리기를 거부한다.
- 내 검색의 조건을 미리 볼 때 갤러리를 변경하지 않는다. 이름 변경·조건 교체·삭제는 미리 본 검색과 보관함이 그대로일 때만 처리한다.

## 1.16.0 — 2026-12-22

- 전체 작업은 화면을 읽을 때 확정한 식별자와 실행 직전의 검사 결과를 교차한다. 실패 기록을 지울 때는 마지막으로 바뀐 시각도 비교한다. 없어진 항목을 조회할 때 같은 상위 경로의 검사 결과는 한 번만 재사용한다.
- 다시 받기 준비가 취소되면 묶음 순서를 복원한다. 실제 시작한 뒤 남은 순서는 계정·경로·분리 설정·목록별로 저장하고 재시작 때 현재 기록과 비교한다.
- `save_results`는 각 보관함의 최근 20회에 대한 집계와 미완료 식별자를 기존 실패 기록과 따로 보관한다. 결과에서 다시 받기를 누르면 그 시점의 보관함과 제한을 재확인한다. 좋아요 탐색 중 아직 발견하지 않은 항목은 복구 대상으로 추정하지 않는다.
- `relink`는 현재 미디어 폴더에서 다른 기록이 쓰지 않는 사진 후보를 읽는다. 승인할 때 두 잠금 아래에서 원래 기록과 파일 상태를 대조해 경로만 연결한다. 별표와 사용자 태그를 보존하고 이전 파일의 중복 판정과 읽기 실패 정보는 폐기한다.
- 내 검색은 보관함마다 최대 50개를 별도로 저장한다. 상대 기간은 적용일을 기준으로 재계산한다. 계정 또는 보관함이 바뀌면 남은 필터와 화면 입력을 비운다.

## 1.15.0 — 2026-12-22

- 파일을 열 수 없을 때와 파일이 지워졌을 때를 구분했다. 이전에는 한 번의 접근 거부로 정상 사진까지 ‘없어진 파일’에 올라갈 수 있었다. 지금은 현재 저장 폴더가 연결돼 있고 파일이 없는 것을 확인한 경우만 대상으로 삼는다. 목록에 보이는 기록과 다른 폴더 구성의 마지막 위치도 확인한다. 파일이 돌아왔으면 선택 재시도와 개별·전체 제외에서 뺀다. 폴더를 다시 훑을 때도 확인하지 못한 파일로 기존 위치와 크기를 덮지 않는다.
- 없어진 파일을 셀 때와 목록을 만들 때 같은 판별 함수를 쓴다. 목록 갱신 중에는 한 번의 검사 결과를 두 작업이 나눠 쓰고, 다음 페이지에만 같은 결과를 이어 쓴다. 새로고침과 실제 파일을 제외하는 동작은 상태를 다시 확인한다. 목록에 필요한 상세 정보는 해당 항목만 읽는다.
- 없어진 파일과 직접 제외를 다시 받을 때는 한 번의 요청 제한을 유지한다. 첫 요청 뒤에는 같은 보관함·목록에서 아직 요청하지 않은 키만 메모리에 두며, 그사이 목록에서 사라진 항목을 건너뛴다. 요청을 넘긴 순서와 저장 성공 여부는 별개다. 다음 묶음은 직접 눌러 시작한다. 처음부터 버튼은 순서만 초기화한다. 계정과 저장 폴더를 바꾸거나 앱을 닫으면 순서를 잊는다.
- 저장 화면에 현재 옵션과 변경 버튼을 넣었다. 홈 폴더 아래의 경로는 화면에서만 줄여 보인다. 설정과 갤러리에서 저장 실패와 사라진 파일의 수를 같은 방식으로 합산한다. 크기 제한으로 다시 받을 수 없는 항목을 선택하면 실제 다시 받을 수 있는 개수를 구분한다.
- 달력에서 최근 7일·30일을 고르면 오늘을 포함해 두 날짜를 한꺼번에 설정한다. 갤러리·폴더 정리·저장 못 한 미디어에서 Ctrl+I와 선택 반전을 지원한다. 불러온 항목만 대상으로 하고 반전 결과가 선택 한도를 넘으면 원래 선택을 유지한다. 좁은 창에서는 도구 단추의 좌우 여백을 줄인다.

## 1.14.4 — 2026-12-21

- **치울 수 없던 ‘파일 없음’ 칸(`luvbox/history.py`의 `_settle_gone_records`)**: 기록이 가리키는 파일이 없으면 갤러리는 ‘파일 없음’ 칸을 보이고, 빠진 파일 목록(`lost_media`)은 그 미디어가 제외됐거나(`missing_choices.ignored=1`) 다른 기록에 파일이 있으면 내놓지 않습니다. 1.14.0~1.14.3의 기록 가져오기는 휴대폰이 받은 파일의 기록을 이 PC의 자리로 옮겨 적었는데, 이 PC에서 이미 지웠거나 다른 이름으로 가진 사진이면 파일 없는 자리를 가리키는 기록이 남았습니다. 갤러리에는 보이는데 목록에는 나오지 않아 치울 방법이 없었습니다(소유자 보관함에서 8,131칸 중 1,208칸: 제외된 것 1,175, 다른 이름으로 있는 것 33).
- **저장을 시작할 때 자리를 비움**: `import_legacy`가 돌아온 파일을 다시 잇고 난 뒤 `_settle_gone_records`를 부릅니다. 먼저 다른 구성의 기록에 파일이 있는 미디어를 `_leave_moved_records`에 맡깁니다(즐겨찾기·직접 붙인 태그·AI 답이 파일 있는 기록으로 감, 제외된 미디어도 같음). 그다음 제외된 미디어에 남은 기록을 `exclude_lost`가 하는 대로 비웁니다(`last_path`에 자리를 남기고 `missing_since`를 적고 중복 해시와 ‘읽지 못한 사진’ 표시를 지움). 자리를 남기므로 파일이 제자리에 돌아오면 다음 저장 때 다시 이어지고, 제외는 그대로입니다.
- **바꾸지 않는 것**: 지금 저장 폴더 안에 있고 없어진 것이 확인된 자리만 비웁니다. 예전 저장 폴더의 자리, 연결되지 않은 드라이브, 통째로 없어진 저장 폴더에서는 아무것도 바꾸지 않습니다. 사람이 한 선택(`missing_choices`)은 건드리지 않고, 파일이 있는 기록과 제외도 안 됐고 다른 곳에도 없는 빠진 파일(고를 수 있는 ‘파일 없음’ 칸)은 그대로 둡니다. 기록 행은 지우지 않습니다.
- **저장마다 드는 시간**: 파일이 있는 흔한 경우는 파일마다 한 번만 보고 넘어갑니다(`os.path.lexists`). 다른 구성의 기록은 키로 찾도록 `CROSS JOIN`으로 순서를 고정했습니다. SQLite에 맡기면 기록마다 표 전체를 읽습니다. 두 구성으로 통째로 저장한 보관함(7,000장씩, 기록 14,000개)에서 0.2초이고, 순서를 맡기면 80초, 파일마다 꼼꼼한 확인을 다 하면 4.4초였습니다.
- **기록 주고받기 제거**: `luvbox/record_share.py`와 `luvbox/record_share_rules.py`, 저장 시작의 가져오기(`_take_in_shared_records`, `JobOptions.record_device`), 창의 두 버튼과 `exportRecords`·`importRecords`, 그 시험 파일 다섯 개를 지웠습니다. 휴대폰판이 2026-12-20에 없어졌고, 위 문제의 원인이었습니다. 저장 폴더의 `LuvBox 기록 (…).luvrec` 파일은 이제 읽지도 쓰지도 않습니다.
- **남긴 것**: 휴대폰 표기(POSIX 경로)로 적힌 공유 사본은 계속 합치지 않습니다(`storage._from_other_kind_of_device`; 판별은 `storage._in_other_notation`으로 옮김). 예전에 들여온 휴대폰의 저장 이력은 계속 이 PC의 저장 이력에서 빠집니다(`run_history._foreign_runs`가 `catalog_meta.record_share`의 `runs`만 읽음). 그 기억은 전처럼 다른 PC의 기록과 합칠 때 옮기지 않습니다. 기록 DB의 표 구조와 설정 파일은 그대로입니다.

## 1.14.3 — 2026-12-20

- **‘비슷함’ 차례로 비교(`luvbox/qt_management.py`)**: `ManagementController`가 비교할 ‘비슷함’ 사진의 키를 줄 세우고(`_begin_series`) 한 장씩 `prepare_alike`를 돌린 뒤, 답(`confirmDelete`, 새 `keepAlike`, `cancelDelete`)마다 다음 사진으로 넘어갑니다. 한 장을 옮기는 규칙은 그대로입니다. 사진마다 비교 창을 따로 거치고, 옮기는 목록에는 그 한 장만 있으며(`run_deletion`·`run_local_deletion`의 한 장 검사), 옮기기 직전에 `kept_alike`가 다시 확인합니다. 여러 장을 한 번에 옮기는 경로는 없습니다.
- **목록을 다시 읽을 때까지 기다림(`luvbox/qt_library.py`)**: 한 장이 휴지통으로 가면 목록을 처음부터 다시 읽어 키 앞의 읽기 번호(`g<n>_`)가 바뀝니다. 다음 사진은 목록이 다 읽힌 뒤(`listSettled`: 읽는 중이 아니고, 카드가 전에 읽은 데까지 다시 읽힘) 새 키(`presentKey`)로 찾습니다. 30밀리초마다 확인하고 30초(`_SETTLE_LIMIT`)가 지나면 차례를 멈춥니다. 목록에서 사라진 사진, 비교를 거절당한 사진, 옮기기 직전 확인에서 남은 사진은 ‘보내지 못한 사진’으로 세고 다음으로 넘어갑니다. 이동 자체가 실패하거나, 저장 같은 다른 작업이 파일을 잡거나, 계정·폴더가 바뀌면 차례를 끝냅니다.
- **시작하는 곳**: ‘비슷함’만 여러 장 고르고 ‘휴지통으로’(전에는 한 장씩 고르라고 거절), 새 도구 버튼 ‘비슷함 차례로 비교’(`compareAlike`: 불러온 카드의 ‘비슷함’ 전부, `loadedAlikeKeys`, 버튼은 `alikeCount`가 있을 때만 보임). 사본과 섞어 고르면 전처럼 사본만 가고 확인 창이 새 버튼을 알려 줍니다. 한 장만 고르면 전과 같은 한 장 비교입니다.
- **비교 창(`assets/qt/AlikeConfirmation.qml`)**: 차례 중에는 창을 닫지 않고 사진만 바꿉니다. 제목에 순번(“(2/5)”)이 붙고 버튼은 ‘이 사진 휴지통으로’, ‘남기고 다음’(마지막 사진은 ‘남기기’), ‘그만하기’입니다. 키보드 초점은 ‘남기고 다음’에 둡니다. 옮기는 동안에는 파일을 놓도록 두 사진을 내리고 버튼을 잠급니다.
- **끝난 뒤 안내**: “‘비슷함’ N장 중 휴지통 이동 M장”에 그대로 둔 사진, 보내지 못한 사진, 비교하지 않은 사진 수를 붙이고, 보내지 못한 까닭은 아래 줄에 적습니다. 첫 사진에서 그만두면 한 장 비교를 취소할 때와 같은 “파일을 유지했습니다”입니다.
- **폴더 정리 탭**: `LocalManagementController`와 `LocalFolderController`가 같은 코드를 물려받아 ‘비슷함 차례로 비교’(`localFolderCompareAlike`)가 같은 방식으로 동작합니다.
- **바뀐 안내 글**: 사본과 ‘비슷함’을 섞어 고른 확인 창의 줄(“‘비슷함’ N장은 그대로 둡니다. ‘비슷함 차례로 비교’로 한 장씩 보낼 수 있습니다.”), 옮기기 직전 확인에서 남은 사진의 안내(`deletion._NEAR_ONLY`), 두 중복 화면의 도움말 카드에서 ‘비슷함’ 줄이 새 버튼을 가리킵니다. 사진 칩의 풍선말은 그 사진의 ‘비교’를 그대로 가리킵니다.

## 1.14.2 — 2026-12-20

- **저장 엔진 gallery-dl 1.32.15 → 1.32.22(`requirements.txt`, `requirements-lock.txt`, `THIRD_PARTY_NOTICES.md`)**: 2026-12-20의 예약 저장이 시작 4초 만에 “X 목록을 읽지 못했습니다”, 10초 뒤 “계정 또는 미디어를 찾지 못했습니다”로 끝났습니다. X가 `x.com/home`에 스크립트 목록(`"ondemand.s"`)이 없는 짧은 화면을 보내기 시작해, 1.32.15가 요청 머리글(`x-client-transaction-id`)을 준비하다 스크립트 이름을 읽지 못하고 `ondemand.s.Nonea.js`를 요청해 404를 받은 것입니다. 1.32.20부터는 그 목록이 있는 `/i/jf/`를 읽습니다(상위 프로젝트 gh#9867). 같은 날 로그인 없이 두 엔진의 준비 단계만 돌려, 1.32.15는 같은 순서로 실패하고 1.32.22는 통과하는 것을 확인했습니다.
- **준비 실패 안내(`luvbox/core.py`의 `_GalleryLogHandler`)**: 엔진이 그 준비에서 남기는 네 줄(`Failed to extract …`: 사이트 확인 키, 스크립트 이름, 키 위치, 애니메이션 프레임)을 `_SITE_CHANGED`(“X가 평소와 다른 화면을 보내 목록을 읽지 못했습니다…”)로 알리고 저장을 끝냅니다(`fatal`, ‘다시 저장’도). 우선순위는 로그인·요청 한도·저장 폴더 원인(3)보다 아래, 일반 오류(1)보다 위인 2라서, 로그인 화면으로 보내진 경우에는 다시 연결하라는 안내가 그대로 남습니다. 뒤따르는 줄(스크립트 404, 엔진의 예기치 않은 오류)은 결과일 뿐이라 알리지 않습니다.
- **X 응답의 오류 글(`luvbox/core.py`)**: 1.32.2x는 응답에 든 오류 글을 모두 작은따옴표로 싼 경고로 다시 남깁니다(1.32.15는 debug). 목록을 계속 읽는 응답에서도, JSON이 아닌 응답은 본문 전체를 남깁니다. 그대로 두면 볼 수 없는 게시물에 딸려 오는 “Authorization: Denied by …” 같은 글이 로그인 만료로 읽혀 저장을 끝냈을 것입니다. `twitter` 로거의 경고이고 전체가 `'…'` 꼴인 줄은 버립니다. 응답의 뜻은 전처럼 요청 보호(`AccountGuard`)와 엔진이 내는 오류 줄이 알립니다. 국가 제한 알림(`'…' (게시물 ID)`)과 연령 제한 알림(큰따옴표)은 꼴이 달라 그대로 보입니다.
- **시작 점검(`entry.py`)**: `--download-smoke`가 기대하는 첫 요청 주소를 `/home`에서 `/i/jf/`로 바꿨습니다.
- **그대로인 것**: LuvBox가 갈아 끼우는 엔진 함수의 이름과 앞쪽 인자(`_GALLERY_HOOKS`), 좋아요 목록 응답의 자리(`data.user.result.timeline.timeline.instructions`), 게시물 하나를 읽는 설정(`tweet-endpoint: restid`). 게시물 하나 요청의 주소와 응답 자리는 엔진 안에서 바뀌었고(`tweet_result_by_rest_id`, `media_entities2`), 로그인 없이 공개 게시물 세 개(사진 둘, 영상 하나)를 읽어 주소·작성자·날짜·본문과 영상의 `video/mp4` 목록이 전과 같은 모양으로 나오는 것을 확인했습니다.

## 1.14.1 — 2026-12-17

- **저장 중 끊긴 연결(`luvbox/protection.py`, `luvbox/core.py`)**: 응답이 없거나 중간에 끊긴 요청(`ConnectionError`, `Timeout`, `ChunkedEncodingError`)은 `RECONNECT_WAITS`(5·10·20·25초)만큼 기다렸다가 같은 주소로 다시 보냅니다. 요청 간격은 그대로 지킵니다. 본문을 받다가 끊긴 파일은 `.part`에 이어받고, 다른 크기는 요청하지 않습니다. 횟수는 목록 응답을 받거나 미디어 본문을 끝까지 읽어야 처음부터 다시 셉니다(머리글만 오고 매번 끊기는 파일을 끝없이 요청하지 않게). 서버가 답한 거부·요청 한도·서버 오류, 그 저장에서 한 번도 연결되지 않은 경우, 저장하지 못한 미디어의 미리보기 요청은 전처럼 기다리지 않습니다. 기다리기 시작할 때와 다음 응답이 왔을 때 `connection` 이벤트와 안내 줄을 보냅니다. 끝내 연결되지 않으면 서버 오류가 아니라 연결 문제라고 알립니다.
- **고른 저장 폴더(`luvbox/qt_app.py`)**: 시작할 때와 같은 계정을 다시 연결할 때 `output_dir`을 계정의 마지막 저장 위치(`record_locations`)로 덮어써서, 고르고 아직 저장하지 않은 폴더를 잊고 예약 저장은 “저장 폴더 변경이 끝나지 않았습니다”로 계속 거절했습니다. 이제 다른 계정으로 바뀔 때만 그 계정의 위치를 씁니다(`_use_account`).
- **저장 폴더 없이 한 중복 검사(`luvbox/qt_library.py`)**: 드라이브가 없으면 모든 사진을 지워진 것으로 보고 해시와 묶음을 지웠습니다. `saved_media_missing`이면 검사하지 않고 폴더를 확인하라고 알립니다.
- **폴더 기록 지우기(`luvbox/qt_local_folder.py`)**: 공용 AI 기록을 쓰지 못하면(`AiProfileError`) 작업 스레드가 답 없이 끝나 그 폴더가 앱을 다시 켤 때까지 잠겼습니다. 어떤 실패든 결과를 알립니다.

## 1.14.0 — 2026-12-15

- **기록 주고받기(`luvbox/record_share.py`, `luvbox/record_share_rules.py`)**: 저장 위치 아래의 ‘기록 내보내기’가 저장 폴더에 기기 종류와 계정을 이름에 담은 `.luvrec` 파일(형식 1)을 쓰고, ‘기록 가져오기’와 저장 시작이 상대 기기 종류가 만든 파일 가운데 기기마다 가장 새 것을 합칩니다. 이 기기에서만 쓰는 표와 끝나지 않은 삭제는 보내지 않습니다. 합치기 전에 기록 DB와 받은 목록의 사본을 떠 두고 실패하면 되돌리며, 손상된 파일은 거절하고 기억하되 지금 열 수 없는 파일은 다음 저장 때 다시 엽니다. 자세한 규칙은 [개발 안내](development.md)의 ‘기록 주고받기’에 있습니다.
- **‘다음 저장에서 다시 받지 않기’**: 지우기 확인창의 스위치가 어디서나 켜진 채 열립니다(이전에는 중복만 볼 때). 끄고 지운 결정은 지운 기기에서만 다시 받게 하고, 다른 기기는 받은 목록에 줄을 남기거나 넣어 계속 뺍니다(`History.keep_out_of_downloads`).
- **저장 전 검사의 임시 파일(`luvbox/core.py`)**: 열린 채 지운 파일을 닫지 못하는 휴대폰 저장공간 때문에, 저장 전 검사가 파일을 닫은 뒤 지웁니다(`NamedTemporaryFile`). Windows에서는 같은 함수라 동작이 그대로입니다.

## 1.13.1 — 2026-12-13

- **엔진 호스트 경계(`luvbox/host.py`)**: 저장 엔진이 자신을 감싼 프로그램에 기대던 지점(파일 교체, GIF 변환기 위치, 출처 태그 쓰기, 손상된 기록 재구성)을 `host` 모듈의 교체 가능한 함수로 모았습니다. 기본값은 기존 데스크톱 동작 그대로이며 `tests/test_host.py`가 기본 동작과 교체 동작을 고정합니다. `history.py`, `login.py`, `media.py`, `metadata.py`, `recovery.py`, `run_history.py`, `qt_app.py`, `qt_library.py`가 이 경계를 거칩니다.
- **안드로이드 판 분리**: 안드로이드 앱은 별도 저장소(white-critter/LuvBox-Android)에서 이 엔진의 사본으로 동작합니다. 엔진은 이 저장소에서 고치고 그쪽 도구로 가져갑니다.

## 1.13.0 — 2026-11-26

- **공용 안전 Helper·저장소·AI 파이프라인 정리**: `luvbox/file_safety.py`(`is_link_stat`, `is_reparse_or_link`, `regular_file_stat`, `normalize_tag`)를 도입해 링크·리파스 포인트와 태그 정규화를 한 곳에 모으고, `history.py`(`ai_embeddings_model_len`·`tweets_hashtags_nonempty` 인덱스, `lost_count` 최소 컬럼 투영, `has_embeddings`/`ai_cleared` 경량 조회)와 `local_store.py`(`record_cursor`/`duplicate_cursor` 키셋 페이지네이션, 클라우드 오프로드 `0 -> 1` 시 `cluster_id=0` 정리 및 싱글턴 정리), `thumbcache.py`(연속 저장 데드밴드 헤드룸)를 보강했습니다. `duplicates.py`, `ai_profile.py`, `storage.py`, `recovery.py`, `deletion.py`, `local_deletion.py`, `ai_pipeline.py`의 경계 검사와 동시성·정리 경로도 함께 다듬었습니다.
- **Qt 컨트롤러 보강**: `qt_local_folder.py`, `qt_library.py`, `qt_app.py`, `qt_records.py`(`refreshRuns()`, 페이지 리셋·로딩 중복 제거·`unsavedMutating`), `qt_gallery.py`(`readyForSize`/`failedForSize` 크기별 신호)의 상태 동기화와 생명주기 가드를 보완했습니다.
- **저장·메타데이터·업데이트·연결·빌드 게이트**: `download_service.py`(`_ProtocolError(UserValueError)`, `_control.respond` 원자적 적용), `unsaved.py`(`remove(kinds=[])` 조기 반환, `counted_attempt` 플래그, `retryable_count()` `size_bytes` 상한 비교), `run_history.py`(저장소 루트·실행 시각 기준 레거시 중복 제거), `metadata.py`(25MiB당 +1초, 최대 +60초 대용량 마감 연장), `core.py`(공용 `Session`·단일 쿠키 복호화·`_retry_sharing_lock`), `updater.py`(`_replace_loop` 재시도·취소 지원 및 2인자 `_replace_with_retry` 유지), `login.py`/`browser_bridge.py`(대리 쌍 없는 서로게이트 거부·`'연결 취소'` 라벨 통일), Chromium/Firefox 확장 `profile.js`(`Array.from(...).slice(0, 200)` 코드 포인트 자르기)·`background.js`(`extension_ready === "gone"` 처리)·`connect.html` 일치, `Launcher.cs` 오프셋 뺄셈 오버플로 방어 및 `package_release.py` `require_user_facing_wording` 검사 범위 확장을 반영했습니다.
- **QML 공용화·UI/UX 및 린트 정리**: `GridBandSelection.qml`(DragHandler 루트 구조), `PreviewShortcuts.qml`, `BatchTagDialog.qml`(`FlatDialog` 계승), `FlatField.clearText()`를 분리해 갤러리·폴더 정리·저장 못 한 미디어 화면의 중복 코드를 줄이고, `SmoothWheel`/`FlatCombo` 터치패드 처리, `UpdateNotice` 680×480 `RowLayout` 줄바꿈, `ConnectionDialog` `onChanged` 포커스 복귀, `SchedulePanel` 사전 안내 및 `popupParent`, `UnsavedReview`/`DuplicateReview`/`LocalFolderView`/`MainWindow` 키보드·IME 초기화와 `PySide6 qmllint` 0 경고를 맞췄습니다.

### 안정화에서 고친 문제

- 폴더 정리 중복 페이지의 커서를 묶음 안에서 표시 순번이 바뀌어도 다음 행을 가리키는 값으로 맞추고, 현재 형식에서 빠진 `local_files_cluster` 색인을 복원합니다. 복구 파일 교체가 실패하면 원본과 보조 파일을 복원하고, 작업 사본의 체크포인트 준비가 실패해도 보조 파일의 확정 기록을 읽습니다.
- 갤러리와 폴더 정리 모두 실제 이동 직전에 클라우드 오프로드 상태를 다시 확인합니다. 사본으로 확인한 뒤 클라우드 전용으로 바뀐 파일은 제자리에 둡니다.
- 기존 실행 파일이 잠겨 첫 이름 변경을 재시도하는 동안 취소와 종료 요청을 처리합니다. 교체가 시작되면 완료 또는 복구까지 기다립니다.
- 썸네일 크기를 바꿀 때 이전 크기의 실패 표시를 지우고 지연 응답을 무시합니다. 폴더 정리 보기 전환 뒤 강조 위치와 실제 다중 선택 상태를 복원합니다. 입력 지우기는 확정 전 한글 조합도 지우며, 같은 저장 게시물의 미리보기가 뒤늦게 준비되어도 읽던 위치를 유지합니다.
- 예약 화면에서 작업 중, 연결 필요, 저장 폴더 필요 상태의 안내를 구분합니다. 저장 못 한 미디어의 터치 스크롤을 복원하고, 일괄 태그 쓰기가 실패했을 때 이전 성공 문구가 남지 않도록 합니다.

## 1.12.13 — 2026-11-25

- 갤러리와 폴더 정리의 정확한 중복 검사는 파일 해시만 계산합니다. 비슷한 사진을 처음 검사할 때 미뤄 둔 dHash를 채우고, 파일이 그대로이면 해시를 채우는 도중 중지해도 기존 묶음을 유지합니다.
- 한 저장 작업에서 같은 첨부를 다시 만나면 첨부 식별자별로 실패·용량 초과 상태를 갱신합니다. 실제 파일이 기록되면 목록에 남길 항목과 최종 실패·용량 초과 집계에서 제거합니다.
- 긴 업데이트 변경 사항에 Tab 초점과 방향키·Page Up·Page Down·Home·End 조작을 추가했습니다. 스크롤이 필요한 경우에만 Tab 이동 순서에 들어갑니다.
- 업데이트 전송이 실패한 시점에 사용자가 받기 취소를 이미 누른 상태라면 전송 오류 대신 취소 처리 경로로 돌아갑니다.

## 1.12.11 — 2026-11-24

- **오류 경계 및 `.isascii()` 패스스루 제거**: `luvbox/user_errors.py`(`UserFacingError`, `UserValueError`, `UserRuntimeError`, `safe_ui_error`)를 도입해 백엔드와 Qt 컨트롤러 전반의 임의 예외 `.isascii()` 직통 노출을 제거하고, `settings.load_settings_with_status`가 손상·충돌 시 `settings_path()` 접근 예외를 덮어쓰지 않고 안전하게 안내하도록 고쳤습니다.
- **저장소·SQLite·중복·삭제·AI 파이프라인 보강**: `storage.py`에 `PRAGMA trusted_schema=OFF`, 허용 테이블·컬럼 기반 DDL 빌더(`_prepare_table`), 스냅샷 부분 기록 보존 및 원자적 교체를 적용하고, `local_store.py`/`history.py` 인덱스 조회(`TEMP B-TREE` 제거, 단일 `favorite_identities` 조회), `deletion.kept_copy` 크기 사전 필터, `clip_classifier.py` EXIF 회전 전 리사이즈·`thumbcache.Recorder.add_bytes` 경로를 정리했습니다.
- **다운로드·미디어·스케줄러·브라우저 확장 안정화**: `review.py` 유예 시간 조정, `download_service.py` 프로세스 잡 핸들 및 시계 역전 방어, `metadata.py` ACL 상속 확인 및 옵션 파일 정리, `scheduled.py` 문화권 무관 시각 형식·5분 알림 닫기·Seen 마커 정리, Chromium/Firefox 연결 페이지(`connect.html`, `extension-page.js`, `background.js`)의 창 단위 포커스 및 중립 문구를 맞췄습니다.
- **QML·컨트롤러·문서 및 3중 비노출 정책**: `qt_records.unsavedMutating`, `qt_updater` 잠금 일관성, `qt_library`/`qt_management`/`qt_local_folder` 종료 가드를 보강하고, `PreviewMetadataButton`·`PreviewTagChip`·`FilterChipCombo` 및 `FolderTile` 타입 델리게이트를 분리했습니다. `dateRange` 680×480 줄바꿈, `datePickerPopup` 로빙 Tab, `tagBatchPopup` `FlatDialog` 통일, `TouchPad` 휠, `qmllint` 0 경고를 달성하고 `AGENTS.md`·`require_user_facing_wording`·`test_user_wording_policy.py`를 추가했습니다.

## 1.12.10 — 2026-11-24

- 갤러리 미리보기의 작성자·해시태그·사용자 태그·AI 태그에 초점 표시와 접근성 이름이 있는 버튼을 사용합니다. 목록 아래로 Tab 초점이 이동하면 버튼이 보이도록 스크롤합니다.
- 컨트롤러 없이 실행한 갤러리 점검 창을 닫을 때 Qt를 정상 종료합니다.
- 폴더 동기화가 커밋된 뒤 중복 검사가 중지되면 목록과 집계를 다시 읽습니다. 이름 변경과 클라우드 상태 변경도 갱신으로 집계합니다. 중복 묶음을 쓰는 트랜잭션에서 취소를 확인하고 중지된 쓰기를 롤백합니다.
- 사본 휴지통 이동 확인을 만들 때 선택한 파일이 속한 묶음만 한 번에 읽습니다. 기존 순위와 같은 바이트를 가진 보관 대상 선택을 유지합니다.
- GIF 변환기가 끝나면 프로세스 종료를 기다리던 작업도 바로 진행합니다. 임시 팔레트 삭제가 실패해도 변환 결과를 유지합니다. 용량 제한을 넘은 임시 파일은 삭제에 성공한 뒤에만 완료 기록을 지웁니다.
- 자동 저장 예약을 조회·등록·해제할 때 Windows 작업 스케줄러의 루트 폴더를 지정합니다. 경로를 지정한 조회에서 작업이 없을 때 반환하는 오류도 빈 상태로 처리합니다.

## 1.12.9 — 2026-11-24

- 갤러리와 폴더 정리의 사진 목록에 Tab으로 초점을 맞출 수 있습니다. 폴더 정리 목록이 숨겨졌거나 창이 최소화된 동안에는 썸네일 요청을 건너뛰고 목록이 다시 보일 때 준비합니다.
- 폴더 목록 갱신 트랜잭션에서 작업 도중과 커밋 직전에 취소를 확인합니다. 취소된 갱신은 롤백하며, 중복 묶음의 남은 항목을 정리할 때는 기존 묶음 인덱스를 이용합니다.
- GIF를 완성한 뒤 중간 MP4를 지울 수 없어도 저장 결과 기록과 다음 미디어 처리를 이어갑니다.
- 업데이트 파일을 교체한 뒤 알림을 닫았다면 설정의 버튼으로 준비 완료 알림을 다시 볼 수 있습니다. 이때 업데이트를 다시 받는 요청은 보내지 않습니다.

## 1.12.8 — 2026-11-24

- 썸네일 공급자가 화면의 요청 크기를 바꿀 때 이전 크기의 대기 작업을 제거하고, 이전 크기의 디코딩이 실패한 뒤 진행하던 재시도 대기를 끝냅니다.
- 폴더 정리의 중복 개수와 묶음 조회는 기존 중복 인덱스를 사용합니다. 중복 검사 결과를 쓰는 트랜잭션 안에서 최신 ‘중복 아님’ 표시를 읽고 적용합니다.
- 저장 컨트롤러는 용량 초과와 미디어 실패 이벤트를 각각 집계합니다. 작업이 종료 결과에 항목별 수치를 보내면 해당 수치를 우선하고, 결과가 없으면 화면과 실행 기록에 이미 수신한 이벤트의 개수를 사용합니다.
- 사용자가 받으려던 릴리스 파일이 사라지고 최신 버전 확인도 실패하면, 업데이트 알림과 저장된 상태에서 해당 버전을 지웁니다. 다시 시도하면 최신 버전 정보를 먼저 읽습니다.

## 1.12.7 — 2026-11-23

- 폴더 정리의 비교 요청은 선택한 파일의 중복 묶음만 같은 SQLite 조회에서 순위를 매깁니다. 기존 즐겨찾기·파일 크기 순서와 동일한 파일의 사본 판정은 유지합니다.
- 썸네일 작업 식별자에 목록 세대를 포함합니다. 새로고침 뒤 이전 디코딩 결과가 현재 목록을 막지 않으며, 이전 크기에서 받은 실패도 현재 화면에 전달하지 않습니다.
- 최근 저장 미리보기를 바꿀 때 새 항목의 상태만 발행합니다. 갤러리의 갱신 필요 상태는 실제로 바뀔 때 알립니다.
- 예약 실행이 `AppDataError`로 설정을 읽지 못하면 저장 폴더 오류와 구분해 안내합니다.
- 업데이트 파일의 준비 단계에서 취소를 확인합니다. 실행 파일 교체 또는 복구가 끝날 때까지 종료를 막는 구간은 파일 이름을 바꾸기 직전에 시작합니다.

## 1.12.6 — 2026-11-23

- 폴더 정리의 중복 목록은 표시할 행을 먼저 고른 뒤 해당 묶음만 순위를 매깁니다. 필터에 가려진 사진도 묶음 순위와 보관 대상 계산에 포함합니다. 같은 파일의 사본을 일괄 선택할 때는 SQLite에서 사본만 반환합니다.
- 갤러리와 폴더 정리의 중복 검토에서 키보드 초점이 이동하면 해당 컨트롤의 좌표로 스크롤 위치를 계산합니다. 이전 휠 이동이 스크롤 위치를 다시 덮어쓰지 않도록 멈춥니다.
- 폴더 정리는 보관할 사진을 비교한 뒤, Windows 휴지통 이동을 요청하기 직전에도 중단 상태를 확인합니다.
- 공유 기록 사본을 교체하기 직전의 상태가 마지막으로 읽은 상태와 달라졌다면 교체를 보류합니다. 교체 중 잠긴 파일을 재시도할 때도 상태를 다시 확인합니다.
- 업데이트 확인, 서명 체크섬 읽기, 실행 파일 받기 중 불완전한 HTTP 응답을 기존 통신 오류로 처리합니다. 받다 만 파일은 정리합니다.

## 1.12.5 — 2026-11-23

- 갤러리 달력의 방향키 이동은 달 경계를 넘고, 다시 열면 선택한 날짜에 초점을 둡니다. 빈 칸은 접근성 탐색에서 제외하고, 날짜 선택은 마우스·키보드·접근성 동작에서 같은 경로를 씁니다.
- 갤러리의 중복 사진 수는 사진별 순위를 계산하지 않고 묶음별 개수를 합산합니다. 중복 목록과 동일한 표시 조건을 공유합니다.
- 폴더 정리의 갱신은 파일을 읽기 전과 목록을 쓰기 직전의 데이터베이스 변경 상태를 대조합니다. 그 사이 다른 작업이 기록을 바꾸면 파일 목록을 다시 읽습니다. 최대 세 번 시도한 뒤에도 충돌이 계속되면 기존 목록을 유지합니다.
- 업데이트 확인 시각을 읽거나 Windows 현지 시각으로 변환할 수 없으면 설정에 미확인 상태를 표시합니다.
- Chromium/Playwright 연결 검사는 외부 호스트의 DNS 조회를 막고 합성 X 페이지 요청을 가로챘는지 검사합니다. 설치된 Chromium과 Playwright가 관리하는 Chromium을 모두 지원합니다.

## 1.12.4 — 2026-11-23

- Windows ICO, 앱의 PNG 및 내장 브라우저 확장 아이콘은 검은 바탕을 가로 폭에 맞추고 1.12.1의 하트 경로 크기와 선 두께를 복원했습니다. 시작 화면의 하트도 원래 크기로 되돌렸습니다. README의 사진 미리보기와 갤러리, 로컬 폴더 중복 검사 화면을 갱신했습니다.
- 갤러리·폴더 정리의 여러 항목 선택 도구는 컨트롤의 실제 너비로 줄바꿈 여부를 정합니다. 중복 도움말은 버튼 바깥에 열고 공간이 부족하면 본문을 스크롤할 수 있습니다.
- `activity`는 비정상적인 과거 상태 값과 유효하지 않은 유니코드 문자를 정리해 새 기록을 보존합니다. `scheduled`는 실행마다 새 로그를 만들고, `unsaved`는 하나의 읽기 트랜잭션에서 항목 수와 목록을 구합니다.

## 1.12.3 — 2026-11-23

- `download_service.py`는 작업 프로세스를 정리하고 실행 중 상태를 해제한 뒤 같은 잠금 안에서 종료 이벤트를 발행합니다. 종료를 받은 직후 다음 저장을 시작할 수 있습니다.
- `local_store.py`는 SQLite 커밋에 실패하면 트랜잭션을 롤백합니다. 실패한 편집이 조회에 남거나 다음 편집을 막는 문제를 고쳤습니다.
- `duplicates.py`는 해시별로 후보 쌍 수를 집계하고 사진 비교를 시작할 때 필요한 묶음만 생성합니다. 후보 수와 기존 비교 순서는 유지합니다.
- `qt_gallery.py`는 화면과 앞뒤에 준비할 타일 범위가 같으면 썸네일 요청을 합칩니다. 파일 상태 확인을 한 곳으로 모아 경로를 해석할 수 없거나 파일이 바뀌었을 때 썸네일을 안전하게 건너뜁니다.
- `qt_updater.py`는 자동 확인 도중 ‘지금 확인’을 눌렀을 때 진행 중인 요청의 결과를 사용자에게 표시합니다. `updater.py`는 서명을 확인한 직후 받기 취소를 확인해 실행 파일을 불필요하게 요청하는 경우를 막습니다.

## 1.12.2 — 2026-11-23

- Qt는 창을 숨긴 상태에서 아이콘과 작업 표시줄의 실행기 경로를 설정한 뒤 표시합니다. 16px에서도 하트가 남도록 앱과 Chrome·Edge·Firefox 확장 아이콘을 다시 만들고, 창 상단과 시작 화면의 로고를 키웠습니다.
- 폴더 경로 확인을 작업 스레드로 옮기고 나중에 선택한 폴더를 우선합니다. 현재 경로가 유지될 때는 검색 필터와 검색어를 함께 유지합니다.
- 폴더를 끝까지 읽지 못하면 기존 정리 상태를 보존합니다. 중복 검사는 새 해시와 파일 크기·수정 시각을 함께 기록하고, 내용이 바뀐 파일의 AI 분석을 갱신 대상으로 되돌립니다. 모든 사진을 중복에서 제외했거나 제외하지 않은 연결 사진이 있는 묶음은 쌍 비교를 생략합니다.
- 다운로드 중 실행 파일이 사라지면 체크섬의 게시 상태를 확인해 릴리스 삭제를 구분합니다. 공개 README의 실제 앱 화면을 사진 예시로 갱신했습니다.

## 1.12.1 — 2026-11-22

1.12.0 배포 후 전체 프로그램·성능·UI/UX·안정성·리팩토링·사용자 문서 검수에서 발견된 문제점과 개선 사항을 반영했습니다.

- **AI 분류·가르치기·공통 프로필 안정성 및 성능 (`luvbox/clip_classifier.py`, `luvbox/ai_pipeline.py`, `luvbox/ai_profile.py`, `luvbox/qt_library.py`, `luvbox/qt_local_folder.py`)**:
  - `clip_classifier.py`에서 `_VERIFIED_LOCK`을 `_SESSION_LOCK`과 분리하고 `get_session()`이 `_SESSION_LOCK` 밖에서 `is_model_ready()`를 먼저 확인하도록 수정해, 실제 ONNX 모델 첫 로드 시 `get_session()` → `is_model_ready()`가 같은 비재진입 잠금을 다시 잡으며 발생하던 교착(deadlock)을 해결했습니다.
  - 아직 특징(임베딩)이 없는 사진에 `분류 가르치기`(`teach_tag`)를 실행할 때 `ai_pipeline.encode_missing_for_teach()`로 대상 사진의 임베딩을 먼저 생성·저장한 뒤 학습하도록 보완하고, 진행 중 취소(`check_stop`/`ScanCancelled`)를 즉시 반영하도록 수정했습니다.
  - `ai_pipeline.scan_and_classify()`에서 `rescore_all=False`일 때 우선 인코딩된 `encoded_first` 사진도 빠짐없이 채점하도록 수정하고, `rescore_all=True`이고 버전이 동일할 때 `rest` 묶음의 중복 재채점을 건너뛰도록 최적화했습니다.
  - `qt_library.py`의 `sync_tag_examples`가 읽기 전용 `_ReadOnlyHistory`를 사용하고 `_refresh()` 시에도 카탈로그 `epoch` 기반 작업이 취소되지 않도록 보존하며, `LocalFolderRepository`에 `_profile_lock`을 도입해 공통 `AiProfileStore` 동시 접근을 직렬화했습니다.
  - 미리보기에서 AI 태그를 `×`로 지울 때 UI 스레드의 동기 `selected()` 호출 없이 워커의 `remove_tag_detailed()` 결과로 피드백과 복원 여부를 판단하고, 직후 도착하는 `"select"` 응답이 상태 안내 문구를 덮어쓰지 않도록 `_preserve_status_serial`을 적용했습니다.
- **저장소·히스토리·로컬 폴더 DB 성능 및 정합성 (`luvbox/storage.py`, `luvbox/history.py`, `luvbox/local_store.py`, `luvbox/qt_local_folder.py`, `luvbox/qt_app.py`)**:
  - `storage.py`의 `_moved_snapshot_edits` / `_apply_moved_mark_edits`에서 갱신된 태그가 삭제 목록에 함께 들어가 지워지던 버그를 수정하고, `source`별 태그 삭제·레거시 `ai_feedback` 정리·`_reconcile_tag_feedback`·`_LOOKED_AT` 복원을 보완했습니다. 또한 병합 시 `_media_score`의 디스크 확인을 허용된 로컬 루트 내부 경로로 한정했습니다.
  - `history.py`에서 중복 인덱스 `media_tags_source`를 제거하고, `replace_ai_tags`의 형제 사용자 태그 조회를 청크 단위 일괄 조회로 바꾸었으며, `_ranked_duplicates` CTE 구체화 및 `duplicate_page(count_total=False)`로 페이지네이션 반복 집계 비용을 줄였습니다.
  - `local_store.py`에서 `path_of()` 상위 폴더 캐시(`_folder_cache`), `_numbers_of` / `set_photos_distinct` 청크 일괄 조회 및 쓰기 잠금 내부 읽기, `scan_duplicates` 후 갱신된 `(filesize, mtime_ns)` 저장을 적용하고, 폴더 정리에서 종류 필터가 걸려 있어도 중복 보기 진입 시 모든 미디어를 조회하도록 수정했습니다.
  - `qt_app.py`에서 시작 시 설정 파일을 한 번만 읽도록(`load_with_status`) 통합하고, `_load_library()`의 `media_roots` SQLite 조회를 `_io_thread` 비동기 작업(`"overlap_roots"`)으로 분리했으며, 폴더 정리 휴지통 작업 중 설정 변경·저장 시작·종료를 상호 잠금으로 보호했습니다.
- **백엔드·업데이터·실행기·확장 안정성 (`luvbox/qt_gallery.py`, `luvbox/qt_management.py`, `luvbox/qt_records.py`, `luvbox/qt_updater.py`, `luvbox/updater.py`, `luvbox/deletion.py`, `luvbox/local_deletion.py`, `luvbox/recovery.py`, `luvbox/duplicates.py`, `luvbox/preview.py`, `luvbox/recycling.py`, `luvbox/core.py`, `luvbox/scheduled.py`, `luvbox/single_instance.py`, `tools/launcher/Launcher.cs`, `assets/browser-extension/*`)**:
  - `qt_gallery.py`의 `_notified` 집합 정리와 오래된 경로 요청 차단, `qt_management.py`와 `qt_records.py`의 `setLibrary` 세대 전환 시 뮤테이션·작업 상태 초기화, `qt_updater.py`의 런처 꼬리표 확인 캐시와 다운로드 취소 시 임시 파일 정리(`clear_downloads`)를 적용했습니다.
  - `duplicates.py`에서 근사 중복 비교 전 확정 그룹을 먼저 커밋해 중간 취소 시에도 완전 일치 묶음을 보존하고, `preview.py`의 2단계 EXIF 방향 태그 탐색, `Launcher.cs`의 손상된 마커 폴더 재추출 및 시작 화면 고해상도 보간 해제, 브라우저 확장의 탭 닫힘 경쟁 상태 방어를 반영했습니다.
- **QML UI/UX·접근성·공통 컴포넌트 리팩토링 및 사용자 문서 정리 (`assets/qt/*.qml`, `docs/browser-login.md`, `docs/사용안내.txt`, `CHANGELOG.md`, `README.md`)**:
  - `TileSelectionCheck.qml`과 `TileMissingPlaceholder.qml`을 추출해 갤러리와 폴더 정리 타일의 중복 QML을 통합하고, 주요 QML 파일에 `pragma ComponentBehavior: Bound`와 `Text.PlainText`를 적용했습니다.
  - `LocalFolderView.qml`에 미리보기 여백 클릭 닫기, 달력 바깥 클릭 닫기, 미리보기 열기 시 스크롤 초기화(`resetScroll`), 최근 폴더 항목·비교 배지·달력 칸 키보드 조작, 빈 화면 버튼 2줄 줄바꿈을 추가했습니다.
  - `FlatCombo.qml`에서 `Ctrl+A` 등 단축키가 가로채지지 않도록 수정하고 팝업 폭을 창 너비 안으로 제한했으며, `ShortcutHelp.qml`·`StatisticsDialog.qml`·`DuplicateReview.qml`·`UnsavedReview.qml`의 키보드 스크롤과 포커스 자동 노출을 보강했습니다.
  - `docs/browser-login.md`에서 클래스명·암호화 알고리즘·루프백 포트·테스트 명령 등 개발자 전용 설명을(`docs/security-review.md`에 보존한 뒤) 걷어내고 일반 사용자용 연결 안내로 재작성했습니다.

## 1.12.0 — 2026-11-21

사용자 지정 AI 태그·공통 AI 프로필·SigLIP 2 전환(Phase 1), 내 PC 사진 폴더를 정리하는 ‘폴더 정리’ 탭(Phase 2), 그리고 전체 프로그램·성능·UI/UX·안정성·문구 검수 수정을 반영했습니다.

- **SigLIP 2 이미지 특징 모델 전환 및 사용자 지정 AI 태그·공통 AI 프로필 (`luvbox/clip_model.py`, `luvbox/ai_anchors.py`, `luvbox/clip_classifier.py`, `luvbox/ai_profile.py`, `luvbox/tag_learner.py`, `luvbox/ai_pipeline.py`, `assets/qt/AiTagManagerDialog.qml`)**:
  - 로컬 비전 모델을 SigLIP 2 Base Patch16-224 양자화 ONNX(768차원)로 전환하고 기본 5개 태그의 사전 계산 텍스트 앵커 및 멀티 라벨 점수화를 도입했습니다.
  - `%LOCALAPPDATA%\LuvBox\ai-profile\profile.sqlite3` 공통 AI 프로필(`AiProfileStore`)에 태그 규칙·학습 예시·가중치를 보관해 X 갤러리와 폴더 정리 탭이 학습 결과를 공유하며, 예시 수에 따라 `anchor` / `neighbor` / `prototype` / `linear`(로지스틱 회귀) 단계로 학습·채점합니다.
  - `classify_batch`를 규칙 종류별 행렬 곱(`E @ W.T`)으로 벡터화하고, 임베딩 BLOB 일괄 디코딩(`b"".join`) 및 `rescore_store` 4096장 단위 스트리밍 재채점을 적용했습니다.
  - 좁은 코사인 분포에서 `linear` 편향 진동을 막기 위해 사전 로짓 보정 이후 가중치·편향 학습률을 분리하고, 배경 임베딩이 축적되면 기존 `neighbor` 규칙이 자동으로 `linear`로 승격되도록 보완했습니다.
  - 다중 사진 `AI 태그 아님` 실행 시 선택된 사진마다 실제 보유했던 AI 태그만 부정 예시로 기록하도록 격리하고, 공유 학습을 끈 개인 가르치기(`shared=False`) 후 재채점 마커(`ai_scored_state`)가 덮어써지지 않도록 수정했습니다.
- **‘폴더 정리’ 탭 (`luvbox/local_store.py`, `luvbox/local_deletion.py`, `luvbox/qt_local_folder.py`, `assets/qt/LocalFolderView.qml`)**:
  - 선택한 폴더 안에는 아무 파일도 쓰지 않고 `%LOCALAPPDATA%\LuvBox\local-folders\<폴더 키>.sqlite3`에 파일 목록·해시·임베딩·태그·‘중복 아님’ 표시를 보관하며, 심볼릭 링크·정션·앱 데이터 폴더·클라우드 전용 파일은 제외합니다.
  - 스캔 시 변경 없는 파일의 메타데이터 재조회를 생략하고 고아 썸네일을 자동 정리(`prune_orphan_thumbs`)하며, 중복 보기가 아닐 때는 코사인 유사도 그래프 계산 없이 중복 배지 수만 경량 조회(`duplicate_badge_count`)하도록 최적화했습니다.
  - 분할된 중복 묶음에서 ‘중복 아님’ 취소·초기화 시 연결된 하위 묶음을 모두 재병합해 코사인 클러스터를 재계산하고, 삭제 후 1장만 남은 묶음 번호를 즉시 정리하도록 수정했습니다.
- **QML UI/UX·바인딩·단축키 및 사용자 문구·문서 개선 (`assets/qt/*.qml`, `luvbox/*.py`, `README.md`, `docs/사용안내.txt`)**:
  - `LocalFolderView.qml`과 `AiTagManagerDialog.qml`의 명령형 대입으로 끊기던 선언적 바인딩 7건을 `Qt.binding`으로 복원하고, `Ctrl+F` 입력 시 즐겨찾기(`F`)가 함께 토글되던 보조키 충돌과 방향키 이동 시 `selectedKey` 동기화를 수정했습니다.
  - `LocalFolderView.qml` 미리보기를 `MediaPreview` + `PreviewZoomControls`로 업그레이드하고, 최근 폴더 빠른 전환 메뉴·폴더 닫기·태그 칩 클릭 필터·검색어 지우기·필터 초기화·중복 도움말 팝오버를 추가했습니다.
  - `ShortcutHelp.qml`을 넓이에 따라 2열로 배치해 1280×860 창에서 화면 밖으로 넘치던 문제를 해결하고 폴더 정리 단축키를 보강했습니다.
  - UI 경계에서 원시 예외 문자열 노출을 막는 `_safe_ui_error`를 적용하고, 앱 전반의 개발·시스템 용어와 내부 경로 안내를 일반 사용자용 한국어 표현으로 정리했습니다.

## 1.11.9 — 2026-11-20

1.11.8 전체 프로그램·UI/UX·문서 검수에서 확인된 QML 상호작용 버그와 사용자 문서의 개발 용어 노출을 수정했습니다.

- **QML 미리보기 스크롤 초기화 및 가로 폭 고정 (`assets/qt/MainWindow.qml`, `assets/qt/PreferencesDialog.qml`)**:
  - `previewDialog`에 `resetScroll()`을 추가해 `onOpenedKeyChanged`와 `onAboutToShow`에서 `previewMetaScroll`과 `bodyScroll`의 세로 `contentY`를 `0`으로 되돌려, 작은 창(`680×480`)이나 태그·본문이 많은 사진에서 스크롤한 뒤 이전·다음 사진으로 넘어가거나 창을 다시 열 때 새 사진의 정보 위쪽이 잘린 채 보이지 않도록 수정했습니다.
  - `previewMetaScroll`과 `preferencesScroll`(`FocusScrollView`)에 `contentWidth: availableWidth`를 지정해, 긴 파일 정보의 `implicitWidth` 때문에 가로 스크롤바 없이도 내용 영역이 가로로 끌리던 문제를 막았습니다.
- **달력 팝업 창 크기 변경 추적 (`assets/qt/MainWindow.qml`)**:
  - `datePickerPopup`의 위치 계산을 `place()`로 분리하고 팝업이 열려 있을 때 `popupHost`의 `width`/`height` 변경을 감지해 `Qt.callLater(datePickerPopup.place)`로 좌표를 다시 맞추도록 수정했습니다.
- **확인 대화상자 이중 신호 제거 (`assets/qt/SchedulePanel.qml`, `assets/qt/DeleteConfirmation.qml`, `assets/qt/AlikeConfirmation.qml`)**:
  - `Dialog.footer`의 `DialogButtons`(`DialogButtonBox`)가 자동으로 `accept()`/`reject()`를 연결하는데도 내부에 중복 선언되어 있던 `onAccepted`/`onRejected`를 제거해 확인·취소 1회 클릭당 `Dialog.onAccepted`/`onRejected`가 두 번 호출되지 않게 했습니다.
- **사용자 문서·문구 정리 (`CHANGELOG.md`, `docs/사용안내.txt`, `assets/browser-extension/README.md`, `assets/browser-extension/PRIVACY.md`)**:
  - `CHANGELOG.md` 하단의 `docs/changelog-detail.md` 링크를 제거하고 과거 항목(`1.10.9`·`1.10.4`·`1.9.2`)의 기술 표현을 쉬운 말로 바꿨습니다.
  - `docs/사용안내.txt`에서 `(auth_token)` 표기를 제거하고, 번들 문서인 `assets/browser-extension/README.md` 및 `PRIVACY.md`에서 발행자 메모·암호화 알고리즘·루프백 포트·개발자 방어 문구를 걷어내 사용자용 안내로 재작성했습니다.

## 1.11.8 — 2026-11-20

1.11.7 전체 코드·성능·UI/UX·문서 검수에서 확인된 중간 이상 오류, 실제 병목, 어색한 UI/UX, 개발 용어 노출을 수정했습니다.

- **저장·서비스·실행 기록 (`core.py`, `download_service.py`, `scheduled.py`, `qt_records.py`)**:
  - `core.py`의 `finalize_gif`·`review_download`·`finalize_reviewed`에 Windows 공유 잠금(`WinError 32/33`, `PermissionError`) 재시도(`_retry_sharing_lock`)를 추가했고, `targets` 재시도 중 `ReviewNever`가 발생하면 기존 기록 유무에 따라 `set_missing_ignored` 또는 `record_declined`와 `archive.add`를 남기도록 수정했습니다.
  - `download_service.py`에서 `_stop` 시그널 확인을 제어 채널·하트비트보다 우선하고, 종료 이벤트(`finished`) 중복 송출 및 제어 파일 `OSError` 시 상태 덮어쓰기를 방지했습니다.
  - `scheduled.py` 실행 로그에 영어 status 대신 한국어 상태(`완료`·`중단`·`실패`)를 기록하고, `qt_records.py`에서 제외/해제 작업에 `OutputGuard`·보호 백업·스냅샷 공개를 적용하며 스냅샷 재사용으로 `unsaved` 목록 중복 디스크 스캔을 제거하고 경고 문구를 보존하도록 보완했습니다.
- **저장소·DB·중복·AI·캐시·복구·휴지통 (`history.py`, `qt_library.py`, `storage.py`, `duplicates.py`, `clip_classifier.py`, `preview.py`, `thumbcache.py`, `recovery.py`, `recycling.py`, `deletion.py`)**:
  - `history.py`의 `_after_clause`에 선행 정렬 열 상·하한 조건을 추가하고 `count_total=False`로 페이지 이동 시 반복 `COUNT(*)`를 피하도록(`qt_library.py`에서 `has_more` 기반 전체 수 유지) 최적화했습니다. `_upsert`의 `missing_since` 보존, `_import_legacy`의 `updated_at` 갱신, `has_media_record()` 추가를 반영했습니다.
  - `storage.py`의 `_valid_roots`에 Windows 대소문자 무시·부모-자식 연결 검사를 추가하고, `_merge_history`에서 동일 행 스킵 및 빈 `image_hashes` 병합 시 기존 클러스터 유지, 병합 후 `media_tags`와 `ai_feedback` 정합성 및 `source='ai'` 중복 정리를 적용했습니다.
  - `duplicates.py`에서 동일 `dhash` 그룹화와 strided bit mask로 근사 중복 비교 속도를 개선하고, `clip_classifier.py`의 번들 모델 손상 시 사용자 캐시 폴백과 `encode_skip_signature` 실제 픽셀 디코드 확인을 추가했습니다.
  - `preview.py`·`thumbcache.py`에서 손상 EXIF(`SyntaxError`/`struct.error`) 방어와 `previews_saved_at` 인덱스·`PRAGMA page_count` 기반 `Cache.prune()` 빠른 경로·`_known_files` 갱신을 추가했습니다.
  - `recovery.py` 같은 초 `kept` 폴더 충돌 처리·`-wal`/`-shm` 정리 순서를 보완하고, `recycling.py`에서 FAT/exFAT의 `st_ino` 변경을 허용하되 NTFS/ReFS는 엄격 서명을 유지하며, `deletion.py` 원시 예외 문자열 유출을 차단했습니다.
- **Qt 컨트롤러·단일 실행·실행기·확장·패키징 (`qt_updater.py`, `qt_app.py`, `qt_library.py`, `qt_gallery.py`, `qt_management.py`, `single_instance.py`, `login.py`, `qt_accounts.py`, `qt_browser_setup.py`, `entry.py`, `Launcher.cs`, `extension-page.js`, `package_release.py`)**:
  - `qt_updater.py`가 다운로드/설치 대기 중 늦게 도착한 확인 실패(`check`)를 무시하고 대기 중인 `install` 앞의 중복 `check`를 건너뛰도록 수정했습니다.
  - `qt_app.py`에서 같은 출력 폴더 재선택 무시, 폴더 마이그레이션 시 강제 새로고침, 이전 작업 `review` 실패 격리; `qt_library.py`에서 `setLibrary` 중복 호출 무시·`ai_counts` 초기화·`ManifestError`; `qt_management.py`에서 `ManifestError`/`RecyclingError` 외 원시 예외 마스킹; `qt_gallery.py`의 `_wanted=None` 초기화와 `_failures` 잠금 내 조기 반환; `single_instance.py`의 `_listen()` 재시도 타이머를 추가했습니다.
  - `qt_accounts.py`·`login.py`·`qt_browser_setup.py`·`entry.py`의 기술 용어·오타(`Firefox` 확장 관리 주소 오류, `선택할`→`있는` 폴더, 예외 클래스명 및 없는 로그 안내)를 정리했습니다.
  - `Launcher.cs`의 공백 포함 무따옴표 경로 `ArgumentTail` 매칭, `Publish` 롤백 복원, `AcquireGate` 비잠금 I/O 즉시 실패 처리를 적용했고, `extension-page.js`의 `finished` 가드 및 `package_release.py`의 체크섬 임시 파일 동시 교체를 적용했습니다.
- **UI/UX·문서 (`assets/qt/*.qml`, `README.md`, `CHANGELOG.md`, `docs/사용안내.txt`, `assets/browser-extension/README.md`, `.github/ISSUE_TEMPLATE/bug.yml`, `docs/development.md`)**:
  - 680×480 미리보기 하단 정보 영역을 `previewMetaScroll`(`FocusScrollView`)로 감싸고, 달력 팝업을 `popupHost` 좌표계로 맞추며, `HelpButton` Esc/숨김 닫기, `RunHistoryDialog` 좁은 창 제목 elide 및 리사이즈 상태 복구, `duplicateStripButtons` 반응형 열 수, `F`/`Delete` 미리보기 오류 배너, `saveReviewDialog` 뒤 영상 일시정지, 최소화 시 회전·진행 애니메이션 중지, `FlatCombo` 항목 폭 제한, `teachMenu` 잠금 비활성화, `SchedulePanel` 삭제 확인 시 취소 버튼 우선 포커스, 용어 통일(‘새 좋아요만’)을 적용했습니다.
  - 사용자 문서·README·CHANGELOG에서 체크섬·내부 버전·PR·개발 용어를 제거했습니다.

## 1.11.7 — 2026-11-19

1.11.6 검수입니다. 지난 다섯 번이 모듈을 차례로 읽었으므로, 이번에는 두 상태가 겹치는 곳, 실패·경계 상황(손상된 설정·기록 파일, 사라진 저장 폴더, 앱 저장과 예약 저장이 겹칠 때), 실제 기록 사본의 수치, 100%·125%·150% 배율과 680×480 창의 모든 화면을 봤습니다.

- **손상된 설정 파일(중간)**: `settings.json`이 JSON 객체로 읽히지 않으면(잘림, 손으로 고침, BOM) 1.11.6은 기본값으로 조용히 열리고(저장 폴더 `사진\LuvBox`), 모든 설정 변경과 저장 시작이 “설정을 저장하지 못했습니다…”로 계속 실패했습니다. `SettingsRepository.update`가 원본을 덮지 않으려고 바뀐 내용을 거부했기 때문입니다. 이제 `load_settings`가 내용 손상(`ValueError`, 객체 아님)을 `SettingsDamaged`로, 지금 읽을 수 없는 경우(`OSError`)를 지금처럼 `AppDataError`로 나누고, `update`는 손상된 파일을 `settings.damaged-<시각>.json`으로 이름만 바꿔(덮어쓰지 않음, 같은 초면 번호를 붙임) 남긴 뒤 새 파일을 씁니다. 잠겨 있거나 권한이 없는 파일은 이전처럼 그대로 두고 변경을 거부합니다. `ApplicationController`는 시작할 때 `settings_damaged()`이면 “설정 파일이 손상되어 처음 설정으로 열었습니다…‘폴더 선택’으로…”를 오류 줄에 보여 줍니다. 읽기는 `utf-8-sig`라 BOM이 붙은 멀쩡한 파일도 읽힙니다(예약 실행의 관대한 읽기도 같음).
- **저장이 끝났을 때의 안내**: 주인님의 실제 마지막 전체 확인 문구는 세 문장이었습니다(“…모두 확인했습니다. 삭제된 게시물이나…빠질 수 있습니다. 저장하지 못한 미디어 1개는 ‘설정 › 고급 › 저장 못 한 미디어’에서…”). 개수는 바로 위 줄에, ‘저장 못 한 미디어 · 보기’는 바로 아래 줄에 이미 있습니다. 전체 확인은 첫 문장만, 새 Like 확인은 “새 Like 확인을 마쳤습니다.”만 남기고(개수 반복과 멈춘 이유는 시작 때 안내), 실패는 “저장하지 못한 N개는 ‘저장 못 한 미디어’에서 다시 시도할 수 있습니다.” 한 문장으로 합쳤습니다(같은 실패를 말하던 “받지 못한 미디어 N개는 건너뛰고…” 문장 삭제). 빠질 수 있다는 설명은 `docs/사용안내.txt`로 옮겼습니다. 실행 기록 창이 일상 결과를 숨기는 머리말(`qt_records._ROUTINE_MESSAGE`)은 그대로 맞습니다.
- **할 수 없는 일·없는 이름을 말하던 안내**: 예약 자동 저장(창 없는 프로세스)이 도는 동안 앱에서 저장하면 “먼저 실행한 작업을 종료해 주세요”가 나왔습니다(`storage.OUTPUT_BUSY_HELP`, `protection._BUSY_HELP`). “예약한 자동 저장일 수 있으니 끝난 뒤 다시 시도해 주세요”로 바꿨습니다(`scheduled._busy`는 같은 상수와 비교). `missing_media_help`의 “메인 화면의 ‘저장 폴더’”는 ‘저장 위치’의 ‘폴더 선택’으로, 직접 제외의 “‘저장 안 함’으로 골랐습니다”(`core._EXCLUDED_DETAIL`, `history`의 직접 제외 목록, 저장 끝 문구)는 실제 버튼인 ‘이 사진 다시 받지 않기’로 고쳤습니다. 실행기 76번(같은 버전 실행 중) 안내는 창을 닫으면 트레이에 남는 1.11.0 뒤의 동작에 맞게 트레이에서 종료하라고 말합니다.
- **작은 창의 미리보기**: 1.11.0에서 제목 줄이 생긴 뒤 680×480 창(1366×768 노트북을 150%로 쓰면 이 높이)에서 태그 칩이 두 줄이면 ‘새 태그’ 입력 줄이 아래 동작 버튼 줄에 반쯤 가려졌습니다. 사진 영역의 최소 높이(`selectedMedia`의 `Layout.minimumHeight`)를 본문을 펼쳤을 때와 같은 24로 두어 사진이 먼저 줄어듭니다.
- **글**: 확장 `README.md`(‘확장 설치·연결 도움말’, ‘X 로그인이 만료됐습니다’)와 `PRIVACY.md`(코드를 체크하면 계정을 확인, ‘계정 다시 확인’), `docs/browser-login.md`의 계정 상태 이름, `docs/사용안내.txt`(종류에 GIF, 직접 제외의 뜻, 전체 확인에서 빠질 수 있는 좋아요)를 실제 화면에 맞췄습니다.
- 검사: `tests/test_regression_1117.py` 10개(손상된 설정을 남기고 다음 변경 저장·같은 초의 두 번째 손상·BOM·지금 읽을 수 없는 파일은 그대로·옮기지 못하면 거부, 시작 안내와 안내가 없는 경우, 앱 문구가 ‘…’로 가리키는 이름이 실제 버튼·메뉴·확장 화면에 있는지, 바쁜 저장 안내, 폴더 없음 안내). `tests/test_qt_preview_size.py`는 680×480에서 태그 줄이 동작 버튼과 붙거나 겹치면 실패합니다. 모두 고치기 전 코드에서 실패하는 것을 확인했습니다. 옛 문구를 확인하던 검사(`test_app_settings`, `test_core`, `test_save_failures`, `test_interactive_save`, `test_excluded_recovery`, `test_qt_records`, `test_records_dialogs_qml`, `test_regression_1109`, `test_unsaved_recording`)는 새 동작·문구로 고쳤습니다.

## 1.11.6 — 2026-11-18

1.11.3~1.11.5에서 바뀐 코드(설정 커밋과 `operationBusy` 분리, 업데이트 자동 확인을 설정으로 옮긴 것, 옮긴 폴더의 표시 병합, 저장 못 한 항목 교체, Shift 범위 기준, 중복 보기 종류 필터)를 다시 읽고, 앱 문구 1,325개와 사용자 문서를 검토했습니다. 중간 이상 오류와 꼭 필요한 성능·구조 변경은 찾지 못해 코드 동작은 바꾸지 않았습니다.

- **문구**: 사용자에게 보이는 문장에서 개발 용어를 뺐습니다. `core._COMPATIBILITY_ERROR`(gallery-dl·setup.ps1), `qt_app`의 시작 실패 상자(Qt 패키지)와 복구 상태(기록 DB), `history._DAMAGED_HELP`(기록 DB), `updater` 오류(체크섬·릴리스 서명), `qt_management`의 잠금 안내(라이브러리 작업), AI 가르치기 결과(사진의 특징), 미리보기 원본 배율 안내(확인된 사진), 통계 창 제목·‘저장된 트윗’ 칸, 작은 미리보기 경고(라이브러리)를 쉬운 말로 바꿨습니다.
- **뜻이 달라진 문구 되돌림**: 1.11.4에서 줄인 `selectDuplicateCopies` 안내 “아래로 스크롤하면 사본 N장을 더 볼 수 있습니다”는 그 사본이 선택되지 않았다는 사실을 빠뜨렸습니다. “아직 불러오지 않은 사본 N장은 아래로 내린 뒤 한 번 더 누르면 고릅니다”로 고쳤고, ‘비슷함’ 제외 안내도 “고르지 않았습니다”로 풀었습니다.
- **설정 안내 복원**: 자동 AI 분류는 모델이 이 PC에 있을 때만 시작합니다(`auto_ai_pending`의 `model_file_present`). 1.11.4에서 지운 안내를 한 줄로 되살렸습니다(`PreferencesDialog.qml` `autoClassifyHint`).
- **문서**: `docs/사용안내.txt`를 사용자용으로 다시 썼습니다(CLIP·해시·확장 버전 이력·검증 문서 경로 같은 개발 내용 제외). `CHANGELOG.md` 1.10.9 항목을 쉬운 말로 바꾸고, README에 처음 한 번 확장을 설치한다는 문장을 더했습니다.
- 검사: `tests/test_qt_preferences_qml.py`가 되살린 안내를, `tests/test_qt_library_controls.py`가 바뀐 사본 선택 안내를 확인합니다.

## 1.11.5 — 2026-11-18

프로그램 검수에서 확인한 중복 보기와 미디어 종류 필터 상호작용 오류를 수정했습니다. 성능·구조 변경은 불필요하여 적용하지 않았습니다.

- **‘영상’·‘GIF’ 필터 상태에서 중복 사진이 비어 보이던 오류**: `LibraryRepository.read`와 `duplicate_copy_keys`가 `duplicate_only=True`일 때도 선택된 `request.media_type`을 그대로 전달해, 사진 해시만 보유한 `duplicate_page`·`duplicate_copy_identities`·레거시 대체 경로가 0건을 반환했습니다. `duplicate_only=True`일 때는 `media_type="all"`을 적용하고, `assets/qt/MainWindow.qml`의 `mediaFilter`(`종류`)에도 `orderChoice`(`정렬`)와 동일하게 `enabled: !window.duplicateMode`를 적용해 중복 보기 중에는 비활성화하며 나가면 기존 종류 선택을 유지하도록 했습니다.
- 검사: `tests/test_duplicates.py`에 `video`·`animated_gif` 조건의 `LibraryRepository.read`·`duplicate_copy_keys`·레거시 대체 경로 회귀 테스트를 추가했고, `tests/test_qt_gallery_reload_qml.py`의 중복 보기 QML 장면에 ‘영상’ 필터 전환·비활성화·복원 확인을 추가했습니다.

## 1.11.4 — 2026-11-18

- 단축키와 설정·갤러리·확인창 설명을 줄였습니다. 확인창에는 대상과 실행 결과를 담았습니다.
- 설정 쓰기 중에도 화면 배치와 편집 상태를 유지합니다. 저장 실패는 현재 입력과 관련된 항목만 되돌리고, 같은 값은 다시 쓰지 않습니다.
- 업데이트 자동 확인 설정은 앱의 설정 저장 경로를 사용합니다. 업데이트 확인 요청이 진행 중이어도 종료 시 설정을 저장합니다.
- 옮긴 폴더의 기록이 같은 백업에서 열렸다면 새 위치에서 바꾼 즐겨찾기·태그를 이전 위치의 최신 기록에 반영합니다. 새 위치에 독립된 기록이 있으면 그 기록을 보존합니다.

## 1.11.3 — 2026-11-18

프로그램 검수에서 재현된 중간 이상 오작동만 고쳤습니다. 화면을 멈추는 성능 문제는 새로 없어 성능 코드는 바꾸지 않았고, 구조 변경도 하지 않았습니다.

- **저장을 멈추게 한 파일이 목록 한도에서 빠지던 것**: `note_unsaved`가 이번 실행의 실패를 500건에서 자르며 앞의 것만 남겼습니다. 그 뒤에 나온 403·410·451은 `refused_now`만 세고 행은 없어, `unsaved.record`가 올린 거부 횟수를 `_forget_orphan_refusals`가 바로 지웠습니다. 다음 저장은 같은 500건을 먼저 채운 뒤 같은 파일에서 다시 멈췄고, 세 번 거부해도 건너뛰지 못했습니다. 한도가 차 있으면 가장 오래된 항목을 빼고 이번 실패를 넣습니다. 장부도 원래 최근 500건만 둡니다.
- **옮긴 폴더를 먼저 열면 그 뒤의 즐겨찾기·태그가 빠지던 것**: 갤러리의 즐겨찾기·중복 검사·AI가 `HistoryStore.for_storage`로 새 위치를 열면 `prepare_storage`가 폴더 안 스냅샷을 기록으로 만듭니다. `adopt_moved_folder`는 기록 파일이 없을 때만 이 PC의 최신 기록을 복사해서, 그 다음 저장은 스냅샷만 남기고 경로만 고쳤습니다. 이제 그 기록의 파일 경로가 모두 옛 폴더를 가리키거나 행이 하나도 없으면, 아직 새 위치의 기록이 아닌 것으로 보고 이 PC의 기록을 넣습니다. 이미 그 위치의 사진을 가리키는 기록은 그대로 둡니다.
- **Shift+클릭이 키보드로 고른 사진부터가 아니던 것**: 방향키가 `selectItem`만 하고 기준 칸을 두지 않은 채, 클릭이 `currentIndex`를 먼저 바꿔 그 칸의 선택을 비웠습니다. `selectRangeTo`는 빈 선택에서 누른 칸만 골랐습니다. 범위를 먼저 정하고, 기준이 없으면 지금 강조된 칸을 기준으로 둡니다.
- **열린 목록에서 Ctrl+A**: 정렬·종류·크기·날짜 기준 목록은 Ctrl+A를 받지 않아 뒤의 갤러리 단축키가 불러온 사진을 모두 골랐습니다. Delete와 같은 조건에서만 동작합니다.
- **정보를 불러오는 중 Delete가 무시되던 것**: `selectItem`이 상세를 비우면 `selectedMissing`이 참이 되어, 아직 없는 파일이 아닌데도 휴지통 확인이 열리지 않았습니다. 열린 상세가 그 칸의 것이 아니거나 파일이 있으면 확인을 엽니다.
- **종료가 입력 중인 설정을 버리던 것**: `requestClose`가 `_closing`을 먼저 세우고 설정 창을 닫았습니다. 영상 용량·계정 칸은 포커스를 잃을 때 저장하는데, 그때는 이미 닫는 중이라 `setPreference`·`setAccount`가 거절했습니다. 종료를 표시하기 전에 포커스를 거두어 그 저장이 먼저 들어가게 했습니다.
- **예약 저장을 한 번 못 읽으면 그 실행을 지나치던 것**: `checkScheduledRun`이 읽기 전에 파일의 크기·시각을 기억했습니다. 그 읽기가 실패하면 다음 확인은 같은 시각이라 아무 일도 하지 않았습니다. 읽힌 뒤에만 시각을 기억합니다.
- 검사: `tests/test_save_failures.py` 1개, `tests/test_moved_folder.py` 1개, `tests/test_qt_library_controls.py` 1개, `tests/test_regression_1112.py` 1개. 기존 갤러리 사용성 장면의 Shift+클릭도 그대로 통과합니다.

## 1.11.2 — 2026-11-18

프로그램 검수에서 확인한 1.11.0 트레이 상주의 부작용 두 가지와 작은 안내 하나를 고쳤습니다.

- **다시 실행하면 두 번째 LuvBox가 뜨던 것**: 1.11.0부터 닫기는 트레이로 숨기기인데, 단일 실행 장치가 없어 시작 메뉴·바탕 화면·예약 실패 알림의 ‘앱 열기’로 다시 실행하면 같은 보관함을 여는 두 번째 프로그램이 떴습니다(숨은 첫 프로그램은 그대로 남음). 새 `luvbox/single_instance.py`의 `InstanceGuard`가 `qt_app.launch`에서 `QApplication` 바로 뒤, 컨트롤러를 만들기 전에 동작합니다. 처음 뜬 앱이 세션 뮤텍스를 소유하고 사용자 전용 `QLocalServer`에서 `show`를 받아 `TrayController.show`로 창을 엽니다. 다음 실행은 `GetNamedPipeServerProcessId`로 찾은 그 프로세스에 `AllowSetForegroundWindow`를 주고 `show`를 보낸 뒤 `ok`를 받으면 0으로 끝납니다. 닫는 중인 앱은 `shutdownStarted`에서 듣기를 멈추고 `launch` 끝, 업데이트 재시작을 띄우기 전에 뮤텍스를 놓습니다. 그 사이의 실행은 뮤텍스를 기다려 첫 앱이 되고, 30초 안에 답도 끝남도 없으면 예전처럼 따로 열린 뒤 1초마다 이름을 넘겨받으려 합니다. 시작 검사(`startup_probe`)에는 적용하지 않습니다.
- **트레이에 둔 동안 끝난 예약 저장이 갤러리에 보이지 않던 것**: 앱은 다른 프로세스가 기록에 더한 사진을 알아채지 않아, 트레이에 켜 둔 동안 예약 저장이 끝나면 직접 새로고침할 때까지 갤러리와 실행 기록이 그대로였고, 예약 실행이 남긴 미분류 사진은 다음 시작까지 분류되지 않았습니다. `ApplicationController.checkScheduledRun`이 60초마다(`_SCHEDULED_POLL_MS`), 그리고 `TrayController.show`에서 `last-scheduled.json`의 크기·수정 시각을 보고, 바뀌었으면 `RecordsController.refresh`, 저장한 것이 있으면 `classifyNewPhotos`와 갤러리 새로 읽기(다른 화면일 때) 또는 `galleryChanged`(갤러리를 보는 중일 때, ‘새 사진 보기’ 버튼)를 합니다. 앱 안의 저장이 끝났을 때와 같은 동작입니다. 닫는 중에는 보지 않고 타이머를 멈춥니다.
- **휴지통 확인창의 파일 목록**: 이름은 앞의 5개만 보여 주면서 나머지를 말하지 않아 개수와 목록이 맞지 않아 보였습니다. `deleteSummary`가 ‘외 N개’ 줄을 붙입니다.
- 검사: `tests/test_single_instance.py`(8개, 이름 고정 밖에는 별도 프로세스로: 두 번째 실행, 닫는 중 기다림과 넘겨받기 시각, 비정상 종료, 답 없음·거절의 30초 뒤 열기, 다른 데이터 폴더, 이름 고정, 실제 `launch`로 트레이의 창 다시 열기와 업데이트 재시작 순서), `tests/test_regression_1112.py`(예약 실행 감지 7개, 삭제 확인 문구 3개).

## 1.11.1 — 2026-11-17

- **시작할 때 업데이트 확인**: `UpdateController.startAutomaticCheck`가 하루 간격(`updater.check_due`) 대신 자동 확인이 켜져 있으면 시작할 때마다 확인합니다. 1.11.0부터 창을 닫으면 트레이에 남으므로, 실행 중에는 `_recheck_timer`(10분 간격)가 `_recheck_if_due`를 불러 마지막 확인에서 `updater.CHECK_INTERVAL`(24시간에서 6시간으로 변경)이 지났을 때 조용히 다시 확인합니다. 실패는 이전처럼 조용히 넘어가고, 받는 중·준비 완료 상태에서는 확인하지 않으며, 종료할 때 타이머를 멈춥니다. 설정 문구는 ‘시작할 때 새 버전 확인’입니다.
- **창 테두리**: 새 `luvbox/window_frame.py`의 `WindowFrame`이 프레임 없는 주 창에 DWM 속성을 줍니다. `DWMWA_WINDOW_CORNER_PREFERENCE`는 보통 창일 때 `ROUND`, 최대화·전체 화면일 때 `DONOTROUND`입니다. `DWMWA_BORDER_COLOR`는 보통 창일 때 시스템 기본값이고, 활성 창이며 `HKCU\Software\Microsoft\Windows\DWM`의 `ColorPrevalence`가 1이면 `AccentColor`를 씁니다. 최대화하면 `COLOR_NONE`입니다. 창의 `activeChanged`·`visibilityChanged`에 맞춰 다시 적용합니다. 모서리 속성을 받지 않는 Windows 10이나 offscreen 같은 다른 플랫폼에서는 `nativeFrame`이 false가 되고, `MainWindow.qml`이 보통 창일 때 1px `Theme.lineStrong` 테두리를 직접 그립니다. Qt 6.10의 `ExpandedClientAreaHint`도 시험했지만, 위쪽 31px이 `WM_NCHITTEST`에서 `HTTOP`을 돌려줘 제목 줄 버튼을 누를 수 없어서 쓰지 않았습니다.
- **중복 보기 도움말**: 세 줄짜리 `duplicateGuide`를 한 줄로 줄이고, 새 `HelpButton.qml`(둥근 ?: 마우스를 올리면 350ms 뒤 열리고 카드 위에서는 유지, 누르면 고정, Esc·바깥 누르기로 닫힘)과 `DuplicateHelpRow.qml`(사진의 배지 모양 + 설명)로 남김·사본·비슷함·중복 아님을 정리했습니다. 안내와 버튼은 둘 다 들어갈 때 한 줄에 놓입니다(`implicitWidth` 비교). ‘화질만 다른 사진 포함’과 ‘사본 일괄 선택’의 툴팁도 한 문장으로 줄였습니다.
- 검사: `tests/test_window_frame.py` 4개, 업데이트 시작 확인·실행 중 재확인 2개를 추가했고, 중복 보기 장면에 도움말 클릭 고정·마우스 올리기·떠나기를 추가했습니다.

## 1.11.0 — 2026-11-17

- `MainWindow.qml`을 프레임 없는 창으로 바꾸고 앱 제목 줄에 접근성 이름·툴팁을 갖춘 최소화·최대화/복원·트레이 숨기기 버튼을 배치했습니다. 가장자리 크기 조절과 제목 줄 이동은 Windows 시스템 동작을 사용합니다. 팝업이 창 버튼을 덮지 않도록 제목 줄 아래에 배치하고 좁은 미리보기의 최소 높이를 조정했습니다.
- `qt_tray.TrayController`가 트레이 아이콘과 열기·설정·종료 메뉴를 소유합니다. 닫기와 Alt+F4는 실행 중 작업을 중단하지 않고 숨기며, 명시적인 종료와 업데이트 재시작은 기존 비동기 정리 경로를 사용합니다. 최대화 상태로 숨겼다 열 때 Windows의 복원 크기를 잃지 않도록 네이티브 상태를 초기화합니다.
- 숨김·최소화된 미리보기는 재생을 중지합니다. 저장 여부·저장 위치 확인이 새로 필요하면 창을 다시 보여 줍니다.
- 설정 쓰기가 실패해 `max_video_mb`를 되돌릴 때 `RecordsController`에도 원래 한도를 전달합니다. 이전에는 화면 설정만 원복되어 재시도 가능한 파일이 재시작 전까지 비활성으로 남았습니다.
- 새 트레이 장면 회귀 검사와 영상 한도 저장 실패 검사를 추가했습니다. 기존 창 위치 검사는 트레이의 명시적 종료 경로를 사용하고, 미리보기 검사에는 제목 줄이 차지하는 공간을 반영했습니다.

## 1.10.9 — 2026-11-17

프로그램 전체 검수(다운로드, 기록/저장소, 라이브러리/AI, 앱/브리지/실행기, QML UI 5개 영역)에서 확인한 중위험 이상 오류·성능 병목·UI/UX 불편을 수정한 릴리스입니다.

- **실행기·예약·업데이트·데이터 충돌 처리**:
  - `Launcher.cs`의 Job Object 플래그에 `JOB_OBJECT_LIMIT_BREAKAWAY_OK`(`0x0800`)를 추가하고 종료 시 핸들을 닫도록 했으며, `luvbox/launcher.py` `spawn_detached`가 `CREATE_BREAKAWAY_FROM_JOB`(`0x01000000`)을 사용(허용되지 않은 상위 Job에서는 `PermissionError` 후 기본 플래그로 재시도)해 예약 실패 알림의 ‘앱 열기’나 업데이트 재시작이 부모 작업 종료와 함께 죽지 않도록 했습니다.
  - `luvbox/scheduled.py`와 `luvbox/qt_schedule.py`에서 읽기 전용 `task_status` 조회가 취소 `Event`를 받아 창 닫기 시 지연 중인 PowerShell 프로세스를 즉시 종료할 수 있게 했습니다.
  - `luvbox/updater.py` `install`이 Windows 공유·백신 잠금(`winerror` 5·32·33)에 대해 짧은 백오프로 재시도하도록 했습니다.
  - `luvbox/qt_app.py` `_start_controller`가 `settings.AppDataConflict` 발생 시 `set_aside_previous()` 진행 여부를 묻고 `AppDataError` 메시지를 그대로 안내하도록 보완했습니다.
- **다운로드 엔진·메타데이터**:
  - `luvbox/core.py` `run_worker`가 `PhotoJob` 안팎의 `CatalogDamaged`를 별도로 보존해 `finally:`의 `HistoryError`나 `error_kind` 초기화에 덮이지 않도록 수정했습니다.
  - 비활성 미디어 형식(`include_videos`/`include_gifs` 끔)이 `review_pending`에 있을 때 빠른 스캔 종료와 보존이 `enabled_pending` 기준으로 동작하도록 수정했습니다.
  - 재시도 실패 후속 기록(`note_unsaved`의 `identity=` 호출)이 앞서 추출한 작성자·크기·게시일 정보를 지우지 않고 `retry_refused` 세부 사유를 유지하게 했습니다.
  - `luvbox/metadata.py` `_preserve_permissions`가 ACL 미지원 파일시스템(exFAT/FAT32 등, `winerror` 1·50·1350) 오류를 무시하고, 실제 권한 오류는 `reason="permission"`으로 보고하게 했습니다.
- **저장소·기록 DB·복구**:
  - `HistoryStore.adopt_moved_root`를 경로 구성 요소 비교(`Path.parts`)로 바꿔 `os.path.normcase` 길이 변화 문자(예: `İ`)에서 경로가 잘리지 않게 하고 `deletion_items.path`도 함께 갱신합니다.
  - `_record_filter`와 `_fileless_elsewhere`에 `missing_since <= finished_at` 조건을 추가해 삭제 뒤 복원·재저장 후 다시 지워진 파일이 옛 삭제 이력 때문에 가려지지 않게 했습니다.
  - 연결 해제된 이전 저장소 루트의 파일 크기 보존(`_drive_disconnected` 확인), Windows 대소문자 무시 `_media_path` 보조 조회, `_lost_items()`의 미연결 드라이브 제외를 보완했습니다.
  - `storage.migrate_records`에서 양쪽에 `.luvbox-history.sqlite3`가 없을 때 `HistoryStore` 전체 스키마를 초기화하고 `PRAGMA journal_mode=DELETE`로 sidecar가 남지 않게 했습니다.
  - `storage._backup_database`와 `recovery.backup_catalog`의 백업 제한 시간을 총 5초가 아니라 진행 멈춤(무진전) 5초(전체 상한 120초)로 바꿨습니다.
- **갤러리·AI·중복·실행 기록**:
  - `LibraryController.shutdown()`에서 AI/중복 스캔 취소 플래그를 세우고, `teach_labels` 모델 내려받기 콜백에서도 `_catalog_request` 무효화를 함께 확인합니다.
  - `_duplicate_counts_loaded`·`_distinct_counts_loaded`·`_ai_counts_loaded`를 분리 추적해 새로고침·삭제·중복 아님 표시가 중간에 취소돼도 누락된 카운트를 다시 조회합니다.
  - `HistoryStore.duplicate_page`에 `(cluster_id, cluster_rank)` 키셋 `after` 커서를 추가해 중복 보기 증분 페이징의 `OFFSET` 밀림을 없앴고, `duplicate_copy_identities` / `duplicate_copy_keys`가 활성 필터와 읽기 전용 연결을 반영하게 했습니다.
  - `UnsavedReview.qml` 다시 저장 버튼 더블클릭 방어와 `RecordsController.retryAll` 중복 큐 방지, `"counts"`보다 대화형·실행 기록·추가 로드 우선 스케줄링, `"missing"` `append` 스냅샷 캐시를 적용했습니다.
- **QML UI/UX**:
  - `MainWindow.qml` `statusLine`에 `Layout.fillWidth`/`Layout.minimumWidth: 0`을 보완해 최소 폭(680px)에서 상태·진행 막대·중단 버튼이 화면 밖으로 밀리지 않게 했습니다.
  - `FlatCombo.qml` 터치패드 `WheelHandler` 스크롤 방향(`- step`)과 `angleDelta.y` 폴백을 수정했습니다.
  - `ConnectionDialog.qml` 스크롤에 `contentWidth: availableWidth`를 지정했습니다.
  - `SchedulePanel.qml`·`ScheduleDialog.qml` 닫기/열기 시 `resetDraft()`로 취소된 잘못된 입력을 초기화합니다.
  - `DuplicateReview.qml`·`UnsavedReview.qml` 타일 및 비교 배지에 `activeFocusOnTab`, `Theme.focus` 테두리, Space/Enter/Return 키보드 조작을 추가했습니다(마우스 클릭 포커스 비침해 유지).

## 1.10.8 — 2026-11-17

프로그램 전체 검수(영역 일곱 곳과 화면 캡처)에서 재현된 문제를 고친 릴리스입니다. 기록 DB의 표 구조, 설정 파일, 브라우저 확장(1.2.0), 릴리스 첨부 이름·체크섬·서명 형식은 1.10.7과 같습니다.

- **옮긴 저장 폴더를 새 위치로 고르면 사진이 모두 ‘파일 없음’이 되던 문제**: 저장 폴더를 탐색기로 옮기거나 이름을 바꾼 뒤(드라이브 문자가 바뀐 경우 포함) 앱에서 새 위치를 고르고 “새 위치에서 시작할까요?”에 동의하면, 폴더 안의 기록 사본만으로 시작했습니다. 그 사본의 파일 기록은 예전 절대 경로를 가리켜 모든 타일이 ‘파일 없음’이 되었고 저장을 다시 해도 연결되지 않았으며, 마지막 저장 뒤에 한 즐겨찾기·태그·‘중복 아님’ 표시는 이 PC의 예전 위치 기록에 남았습니다. 이제 `storage.adopt_moved_folder`가 이 PC의 예전 위치 기록(가장 새 기록)을 새 위치의 기록으로 가져오고(새 위치에 자기 기록이 없을 때만, 원본은 그대로 둠), 폴더 안의 사본이 이 PC가 쓴 것이면 본 것으로 적어 그 오래된 사본이 다시 합쳐지지 않게 합니다(다른 PC가 쓴 사본은 지금처럼 합칩니다). 그다음 `HistoryStore.adopt_moved_root`가 예전 폴더 아래의 파일 기록 가운데 새 폴더의 같은 상대 위치에 파일이 있는 것만 새 경로로 고쳐 적습니다. 한 파일의 두 기록(폴더 방식별)은 같은 경로를 계속 함께 가리키고, 새 위치에 파일이 없는 기록은 예전 경로를 그대로 둡니다. `ApplicationController._prepare_save`의 relocate 분기가 새 폴더가 있을 때 이 함수를 부릅니다. 예전 폴더가 남아 있는 채 새 폴더를 고르는 경로(`migrate_records`)와, ‘저장 못 한 미디어’ 기록부(계정·폴더별)는 바꾸지 않았습니다.
- **중복 보기를 나온 뒤 숨은 버튼이 키를 받던 문제**: 중복 보기의 ‘사본 일괄 선택’·‘중복 검사’나 묶음 카드의 버튼을 마우스로 누르면 키 포커스가 그 버튼에 남았고, 중복 보기를 나온 뒤(버튼이 숨은 뒤)에도 Space가 그 버튼을 눌렀습니다. 일반 갤러리에서 사본이 선택되고, 이어서 Delete를 누르면 중복 보기의 ‘보내기 직전 확인’ 없이 휴지통 확인창이 열렸습니다. 중복 줄의 버튼 다섯 개와 카드의 버튼 세 개, 제목 줄의 통계·단축키·설정, ‘검사 중단’·‘분류 중단’은 Tab으로만 포커스를 받습니다(`focusPolicy: Qt.TabFocus`). 중복 보기를 나올 때 포커스가 보이지 않는 항목에 있으면 격자로 돌려 놓고, `LibraryController.selectDuplicateCopies`는 중복 보기가 아닐 때 아무것도 고르지 않습니다.
- **중복 보기에서 숨은 격자가 키를 받던 문제**: 중복 보기 중에 방향키·Enter·Delete가 보이지 않는 일반 격자로 가서, 고른 적 없는 사진의 미리보기나 휴지통 확인창이 열렸습니다. 중복 보기 동안 격자의 키 처리(`keyNavigationEnabled`, `Keys.enabled`)를 끕니다.
- **Esc로 강조를 지워도 보관함이 그 사진을 기억하던 문제**: Esc 뒤 아래로 스크롤해 다음 묶음을 불러오면 격자가 그 사진 자리로 되돌아가고 강조가 다시 생겼으며, F는 강조가 없는데도 그 사진의 즐겨찾기를 바꿨습니다. Esc가 `LibraryController.forgetOpened`를 불러 열린 사진도 비웁니다(여러 개 선택은 그대로).
- **‘자세히 보기’를 켠 저장 중 창 높이가 파일마다 오르내리던 문제**: 카드가 보이는 동안 창은 커지기만 하고, 카드가 사라질 때 원래 높이로 돌아갑니다. 카드가 보이는 동안 사람이 바꾼 높이는 카드가 사라질 때까지 유지합니다. 최대화한 사이 카드가 사라지면 복원한 창이 커진 높이로 남고 그 높이가 기억되던 것(1.10.7 변경의 부작용)도 고쳤습니다. 창이 보통 창으로 돌아올 때 맞춥니다.
- **썸네일 크기를 바꾸면 고르지 않은 첫 사진이 강조되던 문제**, **날짜 칸의 Delete가 휴지통 확인창을 열던 문제**(1.10.7 단축키), **한글 검색에서 조합 중인 마지막 글자가 검색에 빠지던 문제**(`displayText`로 검색하고 조합이 바뀔 때도 다시 검색)를 고쳤습니다. 마지막 것은 입력기 이벤트를 흉내 낸 장면으로 확인했고 실제 한글 입력기로는 확인하지 못했습니다.
- **‘여러 개 선택’ 중의 끌기**: ‘여러 개 선택’을 켠 동안에는 Ctrl 없이 끌어도 기존 선택에 더합니다. 타일이 격자를 다 덮어, 조금 움직인 클릭이 끌기로 처리되며 고른 것을 모두 버렸습니다. 타일을 눌러 시작한 선택에서는 지금처럼 새 끌기가 선택을 바꿉니다.
- **‘모두 다시 저장’이 거부되는 미디어 하나에서 멈추던 문제**: 사진 서버가 계속 거부하는(403 등) 미디어가 목록에 있으면 선택·전체 다시 저장이 그 미디어에서 오류로 끝나 뒤의 항목을 요청조차 하지 않았습니다. 다시 저장에서는 그 파일만 포기하고(“다시 요청했지만 사진 서버가 이 파일을 거부해 받지 못했습니다.”) 다음으로 넘어가며, 연달아 세 번 거부되면 지금처럼 멈춥니다. Like 저장의 규칙(세 번 멈춘 미디어는 건너뜀, 5xx·시간 초과는 세지 않음)과 거부 횟수는 그대로입니다.
- **Like를 하나도 읽기 전에 끝난 저장이 다음 저장을 전체 확인으로 만들던 문제**: 오프라인이었거나 X가 응답하지 않았거나 시작 직후 중단한 저장(읽은 Like 0, 저장 0)은 파일 상태를 바꾸지 않았으므로 `quick_scan_readiness`가 건너뛰고 그 앞의 저장을 기준으로 삼습니다. 하나라도 읽거나 저장한 뒤 실패한 저장 다음은 지금처럼 전체 확인입니다.
- **작성자 아이디가 진단 문구로 읽히던 문제**: 아이디에 `permission`이나 `ratelimit`이 들어 있으면 그 작성자의 받을 수 없는 파일 하나가 저장 전체를 오류(파일 접근, 요청 한도)로 끝냈습니다. gallery-dl의 “Failed to download <파일 이름>” 줄은 파일 이름을 빼고 판정합니다.
- **AI 자동분류를 한 번 중단하면 그 뒤 자동 분류가 즉시 ‘중단’으로 끝나던 문제**: 중단 표시를 ‘AI 자동분류 실행’ 버튼만 지워, 저장 뒤와 보관함을 열 때 스스로 시작하는 분류가 매번 시작하자마자 끝났습니다. 분류나 가르치기를 시작할 때 표시를 지웁니다. AI 모델을 내려받는 동안에도 ‘분류 중단’과 창 닫기가 듣습니다.
- **걸러 보는 중 표시를 풀면 목록이 맨 위로 가고 미리보기가 닫히던 문제**(1.10.5에서 생김): 즐겨찾기만 보기에서 별을 풀거나, 걸러 보던 내 태그·AI 분류를 지우면 목록 전체를 다시 읽었습니다. 이제 그 타일만 제자리에서 빼고 다음 사진을 엽니다(`removeDeleted`, 뺄 수 없는 경우에만 다시 읽음).
- **중복 보기**: ‘중복 아님’·‘되돌리기’·‘초기화’ 뒤에도 다른 묶음에서 골라 둔 사진이 풀리지 않습니다. 동작 하나마다 남은 카드의 사진이 모두 비었다가 다시 그려지던 것은 타일을 다시 만들지 않고(`Repeater`가 자리 수만 따름) 새 그림이 준비될 때까지 이전 그림을 두어 없앴습니다. ‘사본 일괄 선택’은 아직 불러오지 않은 사본이 있으면 몇 장이 남았는지와 목록을 더 내린 뒤 다시 누르라는 안내를 붙입니다. 중복 보기에서 연 휴지통 확인창과 비교 창은 ‘다음 저장에서 다시 받지 않기’를 켠 채로 엽니다(끌 수 있음). 꺼진 채 보내면 다음 전체 확인 저장이 그 사본을 다시 받아 중복이 되살아났습니다. 일반 갤러리에서는 지금처럼 꺼진 채로 엽니다.
- **‘중복 사진 N’ 칩과 중복 보기 목록의 어긋남**: 중복 검사를 중간에 멈추거나 다른 사본의 기록이 합쳐지면 해시는 있고 묶음은 없는 파일이 생겨, 칩은 200을 말하는데 목록은 비어 있었습니다. `duplicate_counts`는 중복 보기가 나열하는 것(저장된 묶음의 구성원)만 셉니다.
- **사진을 휴지통으로 보낼 때마다 기록 전체를 두 번 복사하던 것**: 삭제 한 번마다 저장 폴더의 기록 사본과 이 PC의 백업을 새로 썼습니다(기록 60MB에서 삭제당 약 0.6초, 그동안 다음 삭제를 시작할 수 없고, 저장 폴더가 동기화 대상이면 매번 다시 올라감). 갤러리의 삭제는 둘을 미루고(`run_deletion(settle=False)`), 마지막 작업 뒤 20초 동안 조용하면 한 번, 그리고 앱을 닫을 때 씁니다(`deletion.settle_records`, 저장이 도는 중이면 저장이 끝에 쓰므로 건너뜀). 삭제 기록의 “남은 사본이 있는가” 조회에 폴더 방식을 넣어 기본 키를 쓰게 했습니다.
- **저장이 끝날 때 보관함 전체 파일 확인이 세 번 겹치던 것**: ‘저장 못 한 미디어’ 개수 요청(없어진 파일 수를 세려고 모든 파일을 확인)이 합쳐지지 않고 쌓였습니다(1.10.7의 휴지통 뒤 개수 갱신 포함). 기다리는 요청은 하나로 합칩니다.
- **휴지통 이동 재시도**(1.10.7)는 조건이 맞지 않아 실행된 적이 없었습니다. 다른 프로그램이 파일을 잡고 있을 때 Shell이 돌려주는 값은 0x80270027이고(Shell이 약 1초 기다린 뒤), 0x80070020이 아닙니다. 이 값이면 한 번 더 시도하고, 그래도 안 되면 “다른 프로그램이 이 파일을 사용하고 있어…”라고 알립니다.
- **그 밖의 화면**: ‘저장 못 한 미디어’의 ‘모두 …’ 버튼을 더블클릭하면 확인 단계까지 한 번에 실행되던 것(직접 제외가 한꺼번에 풀림), 타일을 더블클릭(원문 보기)하면 그 타일이 골라진 채 남던 것을 고쳤습니다. 키가 놓인 버튼은 Enter로도 눌립니다(저장 전 확인 창의 ‘저장’ 등, 지금까지 Space만). 설정의 크기 제한 칸에 숫자를 치다 Esc로 닫으면 치던 숫자가 저장되던 것을 고쳤습니다. X 연결 창은 넓은 창에서 도움말을 연결 영역 옆에 두어, 도움말을 펼쳐도 기본 창 크기에서 스크롤하지 않습니다. 최소 창 크기에서 미리보기의 글이 아래 버튼 위에 겹쳐 그려지던 것, 중복 보기의 버튼이 카드 밖으로 나가던 것, 중복 보기와 ‘저장 못 한 미디어’의 안내문이 목록 자리를 다 차지하던 것을 고쳤습니다. ‘목록에서 지우기’가 실패하면 이유가 남습니다(바로 뒤의 다시 읽기가 지웠음). 보관함을 연 직후 필터를 바꾸면 AI 분류 메뉴와 중복 개수가 비던 것을 고쳤습니다. 저장 화면의 ‘저장하지 못한 미디어 N개가 있습니다’ 옆 버튼은 ‘보기’, 작성자 목록의 첫 줄은 ‘작성자 전체’입니다.
- **작은 수정**: AI 태그를 초기화한 뒤 분류 전인 사진에서 AI와 무관한 내 태그를 지우면 그 사진이 ‘분류 끝’으로 남던 것(1.10.7에서 생김).
- **알려 둘 것**: 다른 PC나 동기화 도구가 바꾼 기록 사본이 합쳐질 때는 지금도 지웠던 즐겨찾기·태그가 돌아올 수 있습니다(지운 표시를 따로 남기지 않기 때문이며 PC 한 대만 쓰면 해당 없음). 새 폴더로 파일을 복사해 새 폴더를 고른 뒤 예전 폴더를 지우면 기록은 예전 폴더를 가리킨 채 남습니다(예전 폴더가 있는 동안의 폴더 변경은 파일을 예전 자리에 그대로 둡니다).

## 1.10.7 — 2026-11-16

- **내 태그 목록과 태그 필터 속도 개선**: 태그가 많은 보관함에서 **내 태그** 목록을 열거나 내 태그로 걸러 볼 때 전체 기록을 훑던 SQLite 실행 계획을 바로잡았습니다(임시 10,000행·사용자 태그 2,000건 기준 목록 5,267ms → 6.3ms, 필터 조회 455ms → 51ms). ‘저장 못 한 미디어 › 없어진 파일’에서 개별 항목을 빼거나 목록을 새로 고칠 때 전체 폴더를 여러 번 다시 훑던 작업도 필요한 범위만 한 번 읽도록 줄였습니다.
- **메타데이터·태그·중복 삭제·재연결 오류 수정**:
  - 게시물 본문이 숫자(`"2026"`)나 `"true"`/`"false"`처럼 보이는 파일에 출처를 심을 때 ExifTool의 JSON 숫자·불리언 해석 때문에 검증에 실패하던 문제를 고쳤습니다.
  - 갤러리에서 빼고(‘다시 받지 않기’) 지워졌던 파일이 제자리에 돌아와 다음 저장에서 다시 연결되면 ‘직접 제외’ 상태도 함께 해제되도록 고쳤고, 다른 폴더 방식에 파일 없는 옛 기록이 먼저 있던 경우에도 옮긴 파일을 제자리에서 찾도록 했습니다.
  - AI 자동분류 태그나 가르친 분류와 같은 이름의 내 태그를 붙였다 지울 때 가르친 분류(`confirmed`)와 AI 평가 기록이 지워지지 않게 고쳤고, `#`·제어문자가 섞인 태그 입력·필터 정규화를 맞췄습니다.
  - AI 자동분류를 중간에 멈추거나 일부만 끝났을 때도 이미 분류된 사진 수와 활성 AI 분류 필터가 즉시 반영됩니다.
  - ‘화질만 다른 사진 포함’ 중복 묶음 안에서 ‘비슷함’ 사진과 그 사본(`사본`)을 함께 골랐을 때도 ‘비슷함’ 사진은 남기고 내용 같은 ‘사본’은 정상적으로 휴지통으로 보냅니다.
  - 파일 잠금 해제 직후 휴지통 이동이 일시적 공유 위반(`0x80070020`)으로 실패하면 짧게 재시도하며, 휴지통 이동 뒤 ‘저장 못 한 미디어’·‘직접 제외’ 개수도 바로 갱신합니다.
- **UI/UX·브라우저 확장 동작 개선**:
  - X 계정 연결 진행 중 **연결 취소**를 눌러도 연결창이 닫히지 않고 취소 처리 뒤 창에 머무릅니다.
  - 갤러리 선택 막대 단추·끌기 선택·중복 보기에서 **Delete**/**Esc** 키와 포커스 동작을 정리했고(Esc로 선택 해제 → 한 번 더 눌러 선택 끝내기), 최대화 창에서 저장 상세 높이가 강제로 바뀌지 않게 했으며, ‘저장 못 한 미디어’ 목록 끝 페이지 축소 시 중복 행 추가·재연결 필요 시 다시 받기 버튼 활성·설정 업데이트 오류 색·영상 용량 제한 입력 바인딩·예약 확인창 닫힘 정리·브라우저 확장 취소/체크 해제 복귀 처리를 바로잡았습니다.
- 기록 DB 구조, 설정 파일, 릴리스 첨부 이름·체크섬·서명 형식은 1.10.6과 같습니다.

## 1.10.6 — 2026-11-16

- **‘비슷함’ 사진을 남길 사진과 비교해 한 장씩 휴지통으로**: 중복 보기에서 크기·화질만 다른 **비슷함** 사진은 1.10.4부터 사본으로 고르지 않아, 필요 없어도 중복 보기를 끈 갤러리에서 다시 찾아 지워야 했습니다. 이제 **비슷함** 사진의 **비교**를 누르거나, 사진을 두 번 눌러 크게 본 뒤 **남김과 비교 후 휴지통으로**(또는 Delete)를 누르면 그 묶음의 남길 사진과 나란히(화소 크기·용량 함께) 보여 주고, **이 사진 휴지통으로**를 누르면 그 한 장만 보냅니다. 보내기 직전에 남길 사진이 그때 보여 준 파일 그대로 있고, 이 사진과 다른 파일이며, 같은 사진으로 다시 확인되는지 보고, 아니면 그대로 둔 뒤 이유를 붉은 글씨로 알립니다. 남길 사진과 같은 사진으로 확인되지 않거나 남길 사진 파일이 없으면 비교 창을 열지 않고 이유를 알립니다(미리보기에서 눌렀다면 미리보기 안에도 적습니다).
- **바뀌지 않은 것**: **사본 N장 선택**·**사본 일괄 선택**은 지금처럼 내용이 완전히 같은 파일만 고르고, 여러 장을 골라 보내거나 묶음을 통째로 골라도 **비슷함**은 휴지통으로 가지 않습니다. 기록 DB 구조, 설정 파일, 브라우저 확장, 릴리스 첨부·서명 형식은 1.10.5와 같습니다.

## 1.10.5 — 2026-11-16

- **갤러리 필터에서 사진이 빠지지 않고 마지막 사진을 못 보던 문제**: 즐겨찾기만 보는 중 즐겨찾기를 해제하거나, 내 태그로 거른 상태에서 그 태그를 지워도 사진이 목록에 남았습니다. AI 분류로 거른 상태에서 미리보기의 해당 태그를 지우거나 같은 이름의 내 태그로 바꿀 때도 그랬습니다. 남아 있는 사진 때문에 다음 페이지를 다 읽었다고 판단해 마지막 사진까지 누락될 수 있었습니다. 이제 이런 변경 뒤에는 필터 결과와 사진 수를 다시 읽습니다. 파일은 지우지 않으며, 현재 필터와 무관한 태그 편집은 보던 목록·선택·미리보기를 유지합니다.
- 기록 DB 구조, 설정 파일, 브라우저 확장, 화면 배치와 릴리스 첨부·서명 형식은 1.10.4와 같습니다.

## 1.10.4 — 2026-11-16

- **브라우저 연결 확장 1.2.0**: 확장의 연결 화면을 LuvBox처럼 어두운 카드와 은은한 붉은 빛으로 바꾸고, 연결 코드 비교 → 연결할 X 계정 → 연결 승인 세 단계를 차례로 밝혀 보여 줍니다. 붉은 주 버튼은 **@아이디 연결** 하나이고, 전달을 마치면 **이 탭 닫기**가 나옵니다. 확장 관리와 도구 모음에는 기본 글자 대신 LuvBox 하트 아이콘이 보입니다. 확장이 없을 때 남는 앱의 연결 페이지도 같은 모양이 되었고, ‘확장 설치·연결 도움말’이 앱의 X 연결 창에 있으며 확장 응답이 없으면 저절로 펼쳐진다고 안내합니다. 확장 1.2.0의 화면과 아래의 동작은 앱의 **X 연결**을 한 번 연 뒤 브라우저 확장 관리에서 LuvBox 확장의 **새로고침**을 누르면 적용됩니다(새로고침 전의 확장으로도 연결은 그대로 됩니다).
- **확장이 앱의 취소를 알아듣게**: 앱에서 연결을 취소하거나 앱을 닫은 뒤 브라우저에서 연결을 누르면 “X 계정을 읽지 못했습니다”가 나와 X 탭을 열었다 닫는 확인을 되풀이하게 했습니다. 이제 “LuvBox 앱이 이 연결을 더 이상 기다리지 않습니다”를 보이고 그 화면을 끝냅니다. 계정 확인이 끝나면(그동안 다른 탭으로 옮기지 않았다면) 연결 화면 탭이 다시 앞으로 오고(전에는 옆에 열려 있던 다른 탭, 예컨대 로그인한 X 탭이 보일 수 있었습니다), 확인용 X 탭을 닫으면 25초를 기다리지 않고 바로 알립니다. 전달한 뒤에는 앱에서 ‘이 계정 연결 승인’을 눌러야 저장된다고 적습니다.
- **받을 수 없는 미디어 하나가 저장을 막던 문제**: X가 더 이상 내주지 않는 미디어(예: 404) 하나가 있으면 매번 저장이 “일부 파일을 저장하지 못했습니다” 오류로 끝나고, 그 때문에 빠른 저장과 예약 자동 저장이 매번 전체 목록 확인이 되었으며 자동 저장 실패 창이 매일 떴습니다. 이제 그런 미디어는 ‘저장 못 한 미디어’에 남기고 저장은 완료로 끝나, 다음 빠른 저장도 빠르게 멈춥니다. 사진 서버가 아예 거부하는(401·403·410 등) 미디어는 전처럼 저장을 멈추되 목록에 남기고, 같은 미디어에서 세 번 멈추면 그다음 저장부터는 건너뛰고 나머지를 저장합니다(‘다시 저장’은 언제든 다시 요청합니다). 서버 오류(5xx)는 대개 잠시 뒤 풀리므로 세지 않습니다. 자동 저장 실패 창은 새로 저장한 것이 하나도 없고 처음 실패한 미디어가 있을 때만 한 번 뜨며, 같은 미디어로는 다음 날 다시 뜨지 않습니다.
- **미리보기 요청 실패가 저장을 멈추던 문제**: 저장하지 못한 미디어의 작은 미리보기를 받다가 한 번 실패하면(거부·시간 초과·끊김·요청 한도) 저장 전체가 멈췄습니다(“사진 서버 접근·연결 오류로 멈췄습니다”, 요청 한도면 “X 요청 한도 때문에 멈췄습니다”). 이제 그 저장의 미리보기 요청만 멈추고 저장은 끝까지 이어집니다. 다만 미리보기가 X 요청 한도에 걸렸다면 결과에 적힌 시각까지는 다음 저장을 시작할 수 없습니다.
- **‘제외 해제’한 미디어가 다음 저장에서 받아지지 않던 문제**: 직접 제외를 해제하면 “다음 저장에서 다시 받으며”라고 했지만, 빠른 저장은 오래된 Like까지 내려가지 않아 받지 않았습니다. 이제 다음 빠른 저장이 그 미디어를 만날 때까지 이어서 확인합니다(“지난번에 건너뛰었거나 제외를 해제한 파일 N개가 나올 때까지는 이어서 확인합니다”). 받지 못하면 ‘저장 못 한 미디어’에 남고 그 뒤 저장은 다시 빠르게 멈춥니다. 모두 해제할 때 기록 DB를 붙잡던 시간도 실제 기록 사본(제외 1,074개)에서 5.3초에서 0.16초로 줄었습니다.
- **휴지통에서 되살린 사진이 갤러리에 돌아오지 않던 문제**: 갤러리에서 휴지통으로 보낸 사진을 Windows 휴지통에서 되살리거나, 없어진 파일이 제자리에 돌아와도 갤러리·직접 제외·없어진 파일 어디에도 다시 보이지 않았습니다. 이제 다음 저장을 시작할 때 제자리에 있는 파일을 다시 연결합니다(폴더 전체를 다시 훑지 않고, 기록이 기억하는 자리만 봅니다).
- **탐색기에서 옮긴 사진이 두 번 보이던 문제**: 작성자별 폴더의 사진을 탐색기로 기본 폴더에 옮기고 한 폴더 방식으로 저장하면, 사진마다 실제 칸과 ‘파일 없음’ 칸이 함께 보이고 사진 수·작성자 목록·통계에 두 번씩 세어졌습니다. 이제 옮긴 자리의 파일을 찾아 연결하고, 지금 없는 예전 자리의 기록은 숨겨 한 번만 셉니다. 옮긴 것을 되돌려도 다음 저장을 시작할 때 한 번만 세도록 정리합니다. 연결이 끊긴 드라이브나 예전 저장 폴더의 기록은 그대로 둡니다.
- **‘화질만 다른 사진 포함’이 글자만 다른 그림을 같은 사진으로 묶던 문제**: 같은 틀에 글자만 다른 그림(주간 일정표 등)이 ‘같은 사진’으로 묶이고, 휴지통으로 보내기 전 확인도 같은 느슨한 기준이라 서로 다른 그림이 ‘사본’으로 휴지통에 갈 수 있었습니다. 이제 작게 줄여 비교한 뒤 작은 쪽 사진의 크기(화소 수로 2048×2048까지)로 한 번 더 비교해 그런 그림은 묶지 않습니다. 작은 쪽이 화소 수로 4096×4096보다 큰 사진은 이 방식으로 묶지 않습니다. 1.10.3 이하에서 만든 묶음은 그대로 남아 있어(서로 다른 그림은 이제 **비슷함**으로 보입니다), ‘화질만 다른 사진 포함’을 켜고 **중복 검사**를 다시 하면 정리됩니다. 그래도 아주 작은 글자 하나만 다른 그림은 화소 비교로 확실히 가를 수 없어, 중복 보기에서 휴지통으로 보내는 **사본**은 내용이 완전히 같은 파일뿐입니다. 크기·화질만 다른 사진은 **비슷함**으로 표시하고 묶음의 **사본 N장 선택**·**사본 일괄 선택**에서 고르지 않습니다. 필요 없으면 중복 보기를 끈 갤러리에서 직접 지우면 됩니다.
- **목록을 다시 읽은 뒤 엉뚱한 사진이 골라지던 문제**: 정렬·필터·검색을 바꾸면 격자가 맨 위로 가면서도 예전 줄 번호의 강조를 그대로 둬, Enter·Space·F·Delete가 보이지 않는 다른 사진에 적용되거나 빈 미리보기가 열렸습니다. 이제 목록을 새로 읽으면 강조를 지우고, 그때 나온 결과 안내도 지워지지 않습니다.
- **갤러리 손질**: 중복 보기에서 즐겨찾기를 바꿔도 미리보기와 보던 자리, 고른 사진이 그대로입니다. 선택한 사진에 태그를 더해도 목록이 맨 위로 가거나 선택이 풀리지 않습니다. 정렬·크기·종류 목록과 필터 칩을 마우스로 고른 뒤에도 방향키·Space·Esc가 사진으로 갑니다(전에는 목록이 키를 받아 정렬이 바뀌었습니다). 작성자·해시태그·내 태그 목록에서 글자를 치면 앞의 @·#를 빼고 그 이름이 있는 줄로 목록이 열리며, Enter나 클릭으로 고릅니다(글자만으로는 필터가 바뀌지 않습니다). 다른 조건 때문에 즐겨찾기가 안 보일 때 “아직 즐겨찾기가 없어요” 대신 “조건에 맞는 사진이 없어요”라고 합니다. 중복 보기에서 사진을 두 번 눌러 크게 보면 그 사진이 골라지지 않습니다.
- **업데이트**: **업데이트**를 누르면 받기 전에 최신 릴리스를 한 번 더 확인해, 그 사이 나온 새 버전을 받습니다. 받으려던 릴리스가 내려졌으면 “인터넷 연결을 확인”하라는 대신 내려졌다고 알리고 새 버전을 다시 찾습니다. **나중에**를 누른 뒤에도 설정의 **지금 확인**이 새 버전을 찾으면 알림이 다시 나옵니다.
- 기록 DB의 표 구조, 설정 파일, 릴리스 첨부 이름·체크섬·서명 형식은 1.10.3과 같습니다. ‘저장 못 한 미디어’ 기록부(`unsaved.sqlite3`)에 서버가 거부해 멈춘 횟수를 세는 표가 하나 늘었고, 이전 버전은 이 표를 읽지 않고 그대로 둡니다.

## 1.10.3 — 2026-11-15

- **조용해진 시작 화면**: 진행 막대와 번갈아 나오던 짧은 문구를 빼고, 문구 한 줄만 바꾸지 않고 보여 줍니다. 새 버전이 아직 풀리지 않았고 이전 버전이 풀려 있으면(보통 업데이트 뒤 처음 열 때) “새 버전으로 업데이트하는 중”, 그 밖에는(처음 실행 포함) “보관함을 여는 중”입니다. 하트 뒤의 붉은 빛은 남기되 깜빡이지 않고, 카드는 560×320에서 420×240으로 작아졌습니다.
- **시작 실패로 잘못 알리던 경우**: 시작 화면이 떠 있는 동안 앱이 창을 그리기 전에 스스로 끝나면, 실행기가 그 순간 앱의 창을 확인하다 오류가 나 앱의 종료 코드 대신 “앱을 시작하지 못했습니다”(종료 코드 75)를 알릴 수 있었습니다(시험에서 400번 중 58번). 이제 앱의 신호나 종료 코드를 그대로 읽습니다. 보통은 앱이 창을 그린 뒤에 실행기가 끝나므로 드문 경우입니다.
- **화면 점검**: 화면(QML)이 Python 쪽에서 읽는 이름 722곳과 신호 처리기 20개가 모두 실제로 있는지 확인했고, 빠진 것은 없었습니다. 이름이 바뀌어 화면이 아무 말 없이 빈 값을 보이는 일을 막는 검사를 더했습니다.
- 그 밖의 화면과 기능은 1.10.2와 같습니다. 기록 DB의 표 구조, 설정 파일, 릴리스 첨부 이름·체크섬·서명 형식도 같습니다.

## 1.10.2 — 2026-11-15

- **저장 화면 카드가 창을 키우는 높이**: 저장 화면에서 **자세히 보기**를 켜 두면 최근 저장한 파일의 카드가 들어갈 만큼 창이 잠시 커집니다. 모니터가 여럿이면 그 한도가 창이 있는 모니터가 아니라 모든 모니터를 합친 높이로 정해져, 낮은 모니터에서는 창이 작업 표시줄 밑과 화면 아래로 넘쳤습니다. 모니터가 하나여도 창이 아래쪽에 있으면 커진 부분이 작업 표시줄에 가려질 수 있었습니다. 이제 창이 있는 모니터에서 작업 표시줄을 뺀 영역 안에서만, 그 영역의 아래끝까지만 커집니다. 창의 위치는 그대로이므로 아래쪽에 있는 창은 덜 커지고, 카드의 나머지는 스크롤로 봅니다. 카드가 사라지면 전처럼 원래 높이로 돌아갑니다.
- 화면과 기능의 다른 부분은 1.10.1과 같습니다. 기록 DB의 표 구조, 설정 파일, 릴리스 첨부 이름·체크섬·서명 형식도 같습니다.

## 1.10.1 — 2026-11-15

- **최대화한 창을 최소화한 채 닫을 때**: 최대화한 창을 최소화하고 작업 표시줄에서 닫으면, 다음에는 최대화되지 않은 채 화면을 거의 채우는 크기로 열렸고 원래의 보통 크기도 잊었습니다. 이제 최대화 상태와 그 전의 보통 크기·위치를 함께 기억합니다.
- **옮긴 뒤 최대화한 창**: 실행하는 동안 창을 옮기거나 크기를 바꾼 뒤 최대화하고 닫으면, 보통 크기·위치가 그 실행을 시작할 때의 값으로 돌아갔습니다(모니터가 여럿이면 다른 모니터에서 열렸습니다). 이제 최대화하기 직전의 보통 크기·위치를 기억해, 최대화를 풀면 그 자리로 돌아옵니다.
- **다른 모니터에서 최대화한 창**: 최대화한 채 다른 모니터로 옮긴 창(Win+Shift+화살표, 또는 끌어서 바로 최대화)은 다음에 처음 모니터에서 열렸습니다. 이제 닫을 때 있던 모니터에서 최대화되어 열리고, 최대화를 풀면 그 모니터의 작업 표시줄을 뺀 영역 가운데에 놓입니다(그 모니터보다 큰 창은 처음 실행 때처럼 줄입니다).
- 화면과 기능의 다른 부분은 1.10.0과 같습니다. 기록 DB의 표 구조, 설정 파일(창 값 `window`의 모양 포함), 릴리스 첨부 이름·체크섬·서명 형식도 같습니다.

## 1.10.0 — 2026-11-15

- **중복 보기의 선택 막대**: 중복 보기에서 사진을 골라 휴지통으로 보내거나 `선택한 N장만 중복 아님`을 누른 뒤, 고른 것이 없는데도 아래쪽에 “0개 선택” 막대가 남았습니다. 이제 고른 사진이 없어지면 막대도 함께 사라집니다. 위쪽의 `여러 개 선택`으로 직접 켠 경우에는 끌 때까지 그대로 있습니다. 갤러리의 일반 보기는 바뀌지 않았습니다.
- 화면과 기능의 다른 부분은 1.9.9와 같습니다. 기록 DB의 표 구조, 설정 파일, 릴리스 첨부 이름·체크섬·서명 형식도 같습니다. 버전 번호는 1.9.9 다음이 1.10.0이며, 앱 안 업데이트는 번호를 숫자로 비교하므로 1.9.x에서 그대로 올라옵니다.

## 1.9.9 — 2026-11-15

- **중복 보기가 보던 자리에 머무름**: 묶음을 `중복 아님`으로 표시하거나, 사본을 휴지통으로 보내거나, 표시를 되돌리면 목록이 맨 위로 돌아갔습니다. 이제 바뀐 묶음만 빠지거나 다시 그려지고, 나머지는 보던 자리에 그대로 있습니다. 아래로 내리며 묶음을 더 불러올 때도 화면이 움직이지 않습니다.
- **사진 몇 장만 ‘중복 아님’**: 묶음 안의 몇 장만 다른 사진일 때, 그 사진을 눌러 고르면 묶음 위에 `선택한 N장만 중복 아님` 버튼이 나옵니다. 누르면 고른 사진만 묶음에서 빠지고 나머지는 묶음으로 남습니다. 뺀 사진은 다음 검사에서도 그 묶음과 다시 묶이지 않고(같은 새 사진이 저장되면 함께 다시 보입니다), `중복 아님 되돌리기`와 `초기화`가 이것도 되돌립니다. 사진은 지우지 않습니다.
- **보조 도구로 타일 고르기**: 중복 보기와 저장 못 한 미디어 화면의 사진 타일을 화면 낭독기 같은 보조 도구로 고를 수 있습니다. 지금까지는 체크 상자라고 알려지기만 하고 그 도구로는 고를 수 없었습니다(갤러리의 타일은 가능했습니다).
- 기록 DB의 표 구조, 설정 파일, 릴리스 첨부 이름·체크섬·서명 형식은 1.9.8과 같습니다. 사진별 표시는 기록 DB의 메모 표에 새 줄(`duplicate_distinct_photos`)로 적고, 이전 버전은 이 줄을 읽지 않고 그대로 둡니다.

## 1.9.8 — 2026-11-14

- **시작할 때 AI 모듈을 불러오지 않음**: 창을 만들면서 AI 분류 이름 다섯 개를 읽으려고 AI 분류 모듈 전체(numpy·onnxruntime)를 불러오고 있었습니다(1.7.0부터). 이 모듈은 불러올 때 Windows에 이 PC가 어떤 기계인지 묻는데(WMI), 그 답이 늦으면 창이 그동안 뜨지 않았습니다. 이름을 따로 두어, 시작할 때와 분류로 걸러 볼 때는 AI 모듈을 불러오지 않습니다. 시작할 때 하던 일이 그만큼 줄고(이 PC에서 약 0.3초 걸리는 모듈 불러오기), 드물게 시작이 멈추거나 창이 뜨기 전에 꺼지던 원인이 없어졌습니다. 창이 뜨기까지의 시간은 재 보면 이전과 비슷합니다. AI 모듈은 사진을 실제로 분류할 때만 작업 스레드에서 불러옵니다.
- 화면과 기능은 1.9.7과 같습니다. 기록 DB의 표 구조, 설정 파일, 릴리스 첨부 이름·체크섬·서명 형식도 같습니다.

## 1.9.7 — 2026-11-14

- **저장 못 한 미디어 화면을 이어서 스크롤**: 쪽을 넘기지 않고, 아래로 내리면 다음 것을 이어서 불러옵니다(갤러리와 같은 방식). 위쪽의 `N개 중 M개 불러옴`이 어디까지 불러왔는지 보여 줍니다. 고른 것을 빼거나 해제해 목록이 줄어도 보던 자리에 그대로 있습니다.
- **Shift·끌기로 고르기**: 타일을 누른 뒤 다른 타일을 Shift+클릭하면 그 사이를 모두 고르고, 끌면 사각형에 닿는 타일을 고릅니다. 가장자리로 끌면 저절로 스크롤하고, Ctrl이나 Shift를 누른 채 끌면 이미 고른 것에 더합니다. Ctrl+A는 불러온 것을 모두 고르고, Esc는 먼저 선택을 풀고 한 번 더 누르면 갤러리로 돌아갑니다. 한 번에 고를 수 있는 수는 2,000개입니다(다시 받기 한 번의 한도와 같습니다).
- **미리보기는 보이는 타일만 읽음**: 미리보기 그림을 목록에 실어 두지 않고, 타일이 화면에 나올 때 이 PC의 미리보기 캐시에서 읽습니다. 목록을 끝까지 내려도 메모리가 그림만큼 늘지 않고, 목록이 더 빨리 열립니다.
- 다른 목록으로 바꾸거나 화면을 다시 열면 앞 목록의 타일이 남지 않고 맨 위에서 시작합니다.
- 기록 DB의 표 구조, 설정 파일, 릴리스 첨부 이름·체크섬·서명 형식은 1.9.6과 같습니다.

## 1.9.6 — 2026-11-14

- **저장 못 한 미디어를 갤러리처럼**: 작은 창의 목록 대신 창 전체를 쓰는 화면에서 사진 타일로 봅니다. 갤러리 위쪽의 `저장 못 한 미디어` 버튼으로 들어가고(저장하지 못한 것과 없어진 파일의 수를 함께 보여 줍니다), **설정 › 고급 › 저장 못 한 미디어**와 저장 화면의 안내도 같은 화면을 엽니다. `← 갤러리`나 Esc로 돌아옵니다. 타일을 눌러 고르면 위의 버튼이 고른 것에만 적용되고, 고르지 않으면 목록 전체에 적용됩니다(전체는 한 번 더 눌러 확인). 두 번 누르면 원문을 엽니다. 타일 크기는 갤러리의 크기 설정을 따릅니다.
- **없어진 파일 정리**: 같은 화면에 `없어진 파일` 목록이 생겼습니다. 저장했지만 폴더에 파일이 없어 갤러리에 ‘파일 없음’ 칸으로 나오던 것들입니다. `다시 받기`는 지금 다시 받고, `갤러리에서 빼기`는 갤러리에서 감추고 다음 저장에서도 다시 받지 않게 합니다. 기록은 지우지 않으며, 뺀 것은 `직접 제외` 목록에서 `제외 해제`로 되돌릴 수 있습니다. 파일이 제자리에 돌아오면 다시 연결됩니다. 저장 폴더 자체가 없을 때(드라이브가 연결되지 않았거나 폴더를 옮긴 경우)는 모든 파일이 없어진 것으로 보이므로 목록을 비워 둡니다.
- **직접 제외 항목의 미리보기**: 전체 목록 다시 확인으로 저장할 때, 직접 제외한 미디어를 지나가면서 미리보기가 없는 것은 작은 그림 한 장을 받아 둡니다. 지금까지는 저장하지 못한 항목만 받았습니다. 한 번의 저장에서 받는 작은 그림의 한도를 200장에서 1,500장으로 올렸고, 미디어는 여전히 저장하지 않습니다.
- 한 화면에 100개씩 보여 줍니다(이전 50개).
- 기록 DB의 표 구조, 설정 파일, 릴리스 첨부 이름·체크섬·서명 형식은 1.9.5와 같습니다.

## 1.9.5 — 2026-11-14

- **중복 아님**: 중복 사진 보기의 묶음마다 `중복 아님` 버튼이 생겼습니다. 같은 사진이 아니거나 모두 남기려는 묶음에 누르면 그 묶음은 목록·중복 사진 수·사본 일괄 선택에서 빠지고, 다음 중복 검사에서도 다시 묶이지 않습니다. 사진은 지우지 않으며 갤러리에는 그대로 있습니다. 그 사진들과 같은 새 사진이 저장되면 새 사진과 함께 다시 보여 줍니다.
- **되돌리기와 초기화**: 방금 누른 것은 위쪽의 `중복 아님 되돌리기`로, 지금까지 표시한 것 전부는 `중복 아님 N개 초기화`로 다시 묶음에 돌려놓습니다. 다시 검사하지 않아도 바로 돌아옵니다. 표시한 묶음이 있을 때만 두 버튼이 보이고, 묶음이 하나도 남지 않으면 빈 화면이 초기화 방법을 알려 줍니다.
- **저장한 사진 자동 AI 분류**: 저장이 끝나면 새로 받은 사진을 알아서 AI 분류합니다. 앱에서 한 저장은 끝난 직후에, 앱을 닫아 둔 동안의 자동 저장(예약)은 그 실행이 끝날 때 분류하고, 남은 것은 앱을 열 때 이어서 분류합니다. 새 사진이 없으면 아무 표시도 하지 않고, 다른 작업(중복 검사 등)이 돌고 있으면 끝난 뒤 시작합니다. AI 모델이 이 PC에 이미 있을 때만 동작하며(‘AI 분류 › AI 자동분류 실행’을 한 번 하면 받습니다), 이 기능이 모델을 내려받지는 않습니다. **설정 › 저장한 사진 자동 AI 분류**로 끌 수 있습니다(기본 켜짐).
- **개발**: 테스트와 빌드 점검이 Qt의 QML 캐시를 실제 캐시 폴더에 쓰지 않습니다(1.9.4 뒤에 올린 커밋 포함).
- 기록 DB의 표 구조와 릴리스 첨부 이름·체크섬·서명 형식은 1.9.4와 같습니다. ‘중복 아님’ 표시는 기록 DB의 기존 메모 표(`catalog_meta`)에 한 줄로 저장하고, 설정 파일에는 `auto_classify` 값이 하나 늘었습니다. 이전 버전은 둘 다 읽지 않고 그대로 둡니다.

## 1.9.4 — 2026-11-14

- **중복 사진 보기에서 하나뿐인 파일이 휴지통으로 가던 문제**: 같은 파일이 폴더 구성 방식(작성자별·한 폴더)마다 한 번씩, 두 번 기록된 라이브러리에서 중복 검사가 그 두 기록을 서로의 사본으로 묶었습니다. 그 "사본"을 휴지통으로 보내면 하나뿐인 파일이 옮겨졌습니다. 작성자별 폴더로 저장한 뒤 사진을 한 폴더로 옮겨 쓰는 라이브러리가 이런 모양입니다. 이제 중복 검사·묶음 보기·사본 선택은 실제 파일을 기준으로 하며, 같은 경로의 다른 기록이나 같은 파일의 다른 이름(하드 링크)은 사본이 아닙니다. 이전 버전이 저장한 묶음도 다시 검사하지 않아도 그대로 걸러집니다.
- **사본을 보내기 직전의 확인**: 중복 보기에서 보내는 파일은 옮기기 직전에, 같은 묶음의 다른 사진 가운데 지금 실제로 있는 다른 파일이 같은 내용인지 다시 읽어 확인합니다(완전히 같은 파일은 SHA-256, ‘화질만 다른 사진 포함’으로 만든 묶음은 화면 비교). 확인되지 않으면 그 파일은 그대로 두고 결과에 "그대로 둔 파일"로 알립니다. 묶음을 통째로 골라도 한 장은 남습니다. 일반 갤러리에서 고른 사진을 지우는 동작은 그대로입니다.
- **갤러리는 파일 하나를 한 번만 보여 줍니다**: 위와 같은 라이브러리에서 같은 사진·영상이 두 칸으로 나오고, 파일이 있는데도 ‘파일 없음’ 칸이 따로 나오던 것을 고쳤습니다. 사진 수, 작성자별 수, AI 분류별 수, 내 태그 수, 중복 사진 수가 실제 파일 수와 맞습니다. AI 자동분류와 중복 검사도 파일마다 한 번만 합니다. 즐겨찾기·내 태그·가르친 분류는 어느 기록에 붙어 있었든 그 파일의 것으로 보입니다. 기록 DB 형식은 그대로이며 기록을 지우거나 합치지 않습니다.
- **미리보기의 태그**: 태그 칩이 이름 없이 ×만 보이고 AI 분류가 내 태그처럼 보이던 것을 고쳤습니다. 새 태그 입력란과 `+ 태그`·`맞아요`·`분류 고치기`를 다른 작은 버튼과 같은 높이와 글자 크기로 키웠습니다.
- **빨간 강조 버튼**: `저장 시작` 같은 주 버튼의 색을 한 단계 낮추고 주변 번짐을 줄였습니다.
- **작은 수정**: 내 태그로 걸러 보던 중 마지막 사진에서 그 태그를 지우면 필터 표시만 꺼지고 목록은 그대로이던 것, F5가 저장 중에는 듣지 않던 것(새로고침 버튼은 됐습니다), 저장 상세의 사진을 읽지 못하면 빈 칸으로 남던 것, 휴지통 확인 창의 긴 안내가 줄바꿈되지 않고 잘리던 것을 고쳤습니다.
- **테스트**: 테스트 파일 하나만 따로 실행하면 실제 앱 데이터 폴더에 테스트용 기록 폴더와 기록 줄이 생길 수 있었습니다(전체 실행만 격리되어 있었습니다). 이제 모든 테스트 파일이 먼저 임시 앱 데이터 폴더로 바꾸고, 그 뒤 실제 폴더를 쓰려 하면 실패합니다. 실제 라이브러리 모양(한 파일에 기록 두 개)을 재현하는 검사 18개를 더했습니다.
- 설정 파일·기록 DB·릴리스 첨부 이름과 체크섬·서명 형식은 1.9.3과 같습니다.

## 1.9.3 — 2026-11-14

- **끌어서 선택 (스크롤한 상태)**: 갤러리를 아래로 스크롤한 뒤 끌어서 선택하면 포인터 아래가 아니라 스크롤한 만큼 더 아래의 사진이 선택되고, 화면이 계속 아래로 흘러갔습니다. 선택 사각형도 포인터와 다른 곳에 그려졌습니다. 맨 위에서만 맞게 동작했고 1.7.0부터 있던 문제입니다. 포인터 위치를 화면 좌표에서 읽도록 고쳤습니다.
- **실행 기록·저장 못 한 미디어 창**: 창이 열린 채 프로그램 창을 줄이면 대화상자 일부가 창 밖에 남던 것을 다시 가운데로 옮깁니다. 모서리 손잡이로 크기를 바꿀 때 모서리가 포인터의 절반만 따라오던 것도 고쳤습니다.
- **정리**: 날짜 입력란의 아이콘과 지우기 버튼 크기를 레이아웃 방식으로 지정하고, 쓰지 않는 import 두 줄을 지웠습니다.
- **테스트**: 갤러리 장면 검사가 드물게 멈추던 원인을 찾았습니다. 테스트가 보내는 키(`QTest.keyClick`)는 Qt가 키를 처리하는 동안 파이썬 전역 잠금을 놓지 않아, 썸네일 크기를 바꾸는 순간 Qt의 이미지 스레드와 서로 기다릴 수 있었습니다(새로 시작한 200회 중 9회). 실제 앱처럼 이벤트로 전달하면 200회 중 0회였고, 그 검사를 그렇게 바꿨습니다. 앱의 동작은 바뀌지 않았습니다.
- 설정 파일·기록 DB·릴리스 첨부 이름과 체크섬·서명 형식은 1.9.2와 같습니다. 1.9.2에서는 릴리스 서명을 확인한 뒤 앱 안에서 받습니다.

## 1.9.2 — 2026-11-14

- **릴리스 서명**: 앱 안 업데이트가 릴리스의 서명을 확인합니다. 지금까지는 받은 `LuvBox.exe`를 같은 릴리스에 있는 체크섬 파일과만 대조해, 받다가 깨진 파일은 걸러 내도 릴리스 자체가 바뀐 경우는 가려내지 못했습니다. 이제 체크섬 파일에 관리자 PC의 Windows 키 저장소에만 있는 키로 만든 서명 한 줄이 붙고, 앱은 들어 있는 공개 키로 그 서명이 이 버전과 이 체크섬에 대한 것인지 확인한 뒤에만 프로그램을 받습니다. 서명이 없거나 맞지 않으면 큰 파일을 받기 전에 멈추고 릴리스 페이지를 안내합니다.
- 1.8.0~1.9.1은 서명 줄을 읽지 않으므로 지금처럼 업데이트됩니다. 서명 확인은 1.9.2부터 그다음 릴리스를 받을 때 적용됩니다.
- 서명은 `SHA256-<버전>.txt`의 셋째 줄(`# luvbox-signature v1 …`)이며 `sha256sum -c`는 주석으로 건너뜁니다. 릴리스 첨부 이름 세 개와 체크섬 줄 형식, 설정 파일·기록 DB는 그대로입니다.
- 처음 받는 `LuvBox.exe`에는 여전히 Windows 코드 서명이 없습니다. 릴리스 서명은 앱 안 업데이트에만 적용됩니다.

## 1.9.1 — 2026-11-14

- **20개까지 붙는 게시물**: X가 2026-11-12에 게시물 하나의 사진·영상 한도를 4개에서 20개로 올렸습니다. 저장은 원래 게시물의 미디어를 개수 제한 없이 모두 따라가므로 저장 코드는 바꾸지 않았습니다. 사진·영상·GIF가 섞인 20개짜리 게시물이 모두 저장되고, 다시 실행하면 모두 건너뛰는 검사를 더했습니다. 사진은 사진끼리 1부터 세고(`작성자_게시물_1.jpg`…`_17.jpg`), 영상·GIF는 게시물 안의 자리 번호를 씁니다(`_video_5.mp4`).
- **받다 만 업데이트 파일 정리**: 업데이트를 받는 중에 앱을 닫으면 받던 파일(최대 릴리스 크기)이 다음 업데이트 때까지 남았습니다. 이제 앱을 시작할 때 10분 넘게 손대지 않은 것을 지웁니다. 다른 LuvBox가 받고 있거나 방금 받은 파일은 건드리지 않고, 이 정리는 접속하지 않습니다.
- **실행기는 확인한 그 파일만 풉니다**: 새 버전을 처음 푸는 동안 다른 LuvBox가 업데이트로 `LuvBox.exe`를 바꿔도, 실행기는 처음에 확인한 파일을 끝까지 풀어 그 버전을 실행합니다. 풀기 전에 이미 바뀌어 있었다면 "방금 다른 버전으로 바뀌었습니다. 다시 실행해 주세요"라고 알립니다(종료 코드 77). 전에는 풀기에 실패하거나 "손상되었습니다"로 잘못 안내할 수 있었습니다.
- 설정 파일·기록 DB·릴리스 첨부 이름과 체크섬 형식은 1.9.0과 같습니다. 1.8.0·1.9.0에서는 알림의 **업데이트**로 받습니다.

## 1.9.0 — 2026-11-14

- **화면 전체 개편**: 색·간격·모서리·글자 크기를 테마 파일 하나(`assets/qt/Theme.qml`)로 모으고 모든 화면과 대화상자가 같은 값을 씁니다. 기능과 데이터 형식은 그대로입니다.
- **은은한 붉은 빛**: 시작 화면의 붉은 빛을 앱에도 넣었습니다. 창 위쪽과 로고 뒤, 대화상자 위쪽에 빛이 번지고, 카드는 위가 살짝 밝고 가는 테두리가 있습니다. 저장이 진행되는 동안에는 저장 화면의 빛이 천천히 밝아졌다 어두워집니다.
- **버튼 위계**: 빨간 강조 버튼은 화면·대화상자마다 하나입니다(저장 화면의 **저장 시작**, 확인 창의 확인 동작). 켜진 필터는 옅은 붉은 칩, 지우는 동작은 붉은 글씨, 닫기·취소는 조용한 버튼으로 구분합니다. 1.8.0까지는 켜진 필터와 즐겨찾기까지 같은 빨간 버튼이라 한 화면에 여러 개가 보였습니다.
- **갤러리 상단 두 줄**: 첫 줄은 검색·정렬·종류·크기, 둘째 줄은 빠른 필터(즐겨찾기, 중복 사진, AI 분류, 작성자, 해시태그, 내 태그, 날짜)와 미리보기·새로고침·여러 개 선택입니다. 작성자·태그 목록은 ‘필터’ 버튼을 펼치지 않아도 바로 보이고, **날짜**를 누르면 기준과 범위가 옆에 펼쳐집니다. 걸린 필터가 있을 때만 **× 필터 지우기**가 나옵니다. 정렬·종류·크기 목록에는 무엇을 고르는 목록인지 이름이 붙었습니다.
- **상태 한 줄**: 네 군데에 나뉘어 있던 안내(불러오기 오류, 적용된 필터, 작업 진행, 휴지통·즐겨찾기 안내)를 사진 수 옆의 한 줄로 합쳤습니다. 왼쪽에 사진 수와 필터, 오른쪽에 가장 최근 안내와 진행 막대·중단 버튼이 나옵니다. 보관함 작업과 파일 관리가 함께 말할 때는 나중에 바뀐 쪽을 보여 줍니다.
- **선택 막대**: 여러 개 선택 중에 쓰는 동작(불러온 항목 선택, 선택 해제, 분류 가르치기, 태그 추가, 휴지통으로)을 창 아래 막대로 옮겨, 선택을 시작해도 사진이 아래로 밀리지 않습니다. 선택은 시작한 버튼(**선택 끝내기**)이나 Esc로 끝냅니다. 선택 칸은 테마에 맞는 체크 표시로 바꿨습니다.
- **통계·단축키·새로고침**: 통계와 단축키는 제목 줄에서 한 번에 엽니다(S, F1도 그대로). 저장 중에 새 사진이 생기면 **새로고침** 버튼이 **새 사진 보기**로 바뀌어 켜집니다.
- **설정**: 한 줄에 항목 하나(왼쪽 이름, 오른쪽 스위치·목록)로 정리했습니다. 넓은 창에서는 두 단으로 나뉘어 **고급**을 펼쳐도 스크롤 없이 보이고, 좁은 창에서는 한 단으로 쌓입니다. 스크롤 막대가 입력란의 오른쪽 끝을 가리던 것을 고쳤습니다.
- **대화상자**: 실행 기록, 저장 못 한 미디어, 통계, 단축키, X 연결, 자동 저장, 확인 창의 머리말·여백·버튼 위치를 같은 틀로 맞췄습니다. 버튼은 오른쪽에 모이고 닫기·취소가 마지막입니다. 단축키 안내는 넓은 창에서 두 목록을 나란히 보여 주고, 휴지통 확인과 자동 저장 창은 내용만큼만 커집니다. X 연결 창은 연결이 진행되는 동안 승인 단계의 버튼만 강조합니다.
- **풍선말**: 버튼의 풍선말은 잠시 머물러야 나오고, 누르면 포인터가 나갔다 올 때까지 사라집니다. 누르기 전 상태를 설명하는 풍선말이 남던 것을 막습니다.
- **메뉴가 열려 있을 때의 글자 단축키**: AI 분류·분류 가르치기 메뉴가 열린 동안 B·D·S·F가 뒤의 갤러리에 전달되던 것을 막았습니다.
- **앱 안 업데이트로 받는 첫 버전**: 1.8.0을 쓰고 있다면 알림의 **업데이트**로 받습니다. 릴리스 첨부 이름과 체크섬 형식은 1.8.0과 같습니다.

## 1.8.0 — 2026-11-12

- **파일 하나로 배포**: ZIP을 풀 필요 없이 `LuvBox.exe` 하나를 받아 실행합니다. 작은 실행기 뒤에 압축한 앱을 붙인 파일이며, 새 버전을 처음 실행할 때 한 번만 `%LOCALAPPDATA%\LuvBox\app\<버전>`에 풀고 다음부터는 풀지 않고 바로 시작합니다. 풀기 전에 붙어 있는 앱의 SHA-256을 확인해 손상되었거나 받다가 끊긴 파일은 실행하지 않습니다. 지금 버전과 바로 이전 버전의 폴더만 남깁니다. PyInstaller의 한 파일 방식은 실행할 때마다 266MB를 다시 풀어 시작이 4.4초에서 8.8초로 늘어나 쓰지 않았습니다.
- **시작 화면**: 앱 창이 그려질 때까지 검정·빨강 시작 화면을 보여 줍니다. 처음 실행에서는 “처음 실행 준비 중 · 한 번만 걸려요”와 풀기 진행 막대를, 그 뒤에는 “보관함을 여는 중”을 보여 주고 그 아래에 짧은 문구가 번갈아 나옵니다. 그림은 아이콘과 같은 방식으로 코드에서 그립니다.
- **앱 안에서 업데이트**: 시작할 때 하루에 한 번 GitHub의 최신 릴리스를 확인하고, 새 버전이 있으면 저장·갤러리 화면 위에 변경 사항과 함께 알립니다. **업데이트**를 눌러야만 새 `LuvBox.exe`와 체크섬 파일을 받고, SHA-256과 파일에 적힌 버전을 확인한 뒤 지금 쓰는 `LuvBox.exe`와 바꿉니다. 실행 중인 앱은 건드리지 않으며 **지금 다시 시작**을 누르거나 다음에 열 때 새 버전이 열립니다. 설정의 업데이트에서 자동 확인을 끄거나 **지금 확인**을 누를 수 있습니다. 확인 요청에는 이 PC나 계정에 관한 정보를 담지 않습니다.
- **업데이트 뒤에도 유지되는 예약**: 자동 저장 예약이 버전마다 이름이 다른 실행 파일 대신 `LuvBox.exe`가 있는 자리를 실행합니다. 앱 안에서 업데이트하면 같은 예약이 새 버전을 실행합니다. 1.7.x 이하에서 만든 예약은 한 번 ‘현재 버전으로 변경’이 필요합니다.
- **작업 표시줄 고정**: 실행 중인 창을 작업 표시줄에 고정하면 버전별 폴더의 파일이 아니라 `LuvBox.exe`가 고정됩니다. 시작 화면과 앱 창은 한 단추로 묶입니다.
- **빈 화면과 불러오는 문구**: 갤러리·통계·실행 기록·저장 못 한 미디어의 빈 화면과 불러오는 문구, 자동 저장 예약 요약을 시작 화면과 같은 말투로 정리했습니다(“아직 사진이 없어요 · 저장 화면에서 좋아요를 담아 보세요”). 오류 안내는 그대로입니다.
- **릴리스 구성**: 릴리스 첨부는 `LuvBox.exe`, `SHA256-<버전>.txt`, `LuvBox-<버전>-source-licenses.zip` 세 개입니다. 소스와 라이선스 고지는 EXE에 넣지 않고 같은 릴리스의 ZIP으로 제공합니다. 설치된 앱이 찾는 첨부 이름과 체크섬 형식은 테스트로 고정해, 이후 릴리스가 바꾸면 빌드 전에 드러납니다.
- **빌드 검사**: 시작 검사가 풀린 앱이 아니라 배포하는 `LuvBox.exe` 자체를 실행기부터 실행합니다. 패키징은 그 파일 안의 앱이 검사한 앱 폴더와 파일 하나하나 같은지 대조합니다.
- **1.7.x에서 올 때**: 1.8.0은 한 번 직접 받아야 합니다. 설정·계정·사진·기록은 그대로 이어지고, 다음 버전부터는 앱 안에서 받습니다.

## 1.7.0 — 2026-11-12

- **통계가 ‘불러오는 중’에서 멈추던 문제**: 통계 창은 1.6.x 내내 값을 표시하지 못했습니다. 결과를 화면으로 보내는 신호의 자료형이 잘못되어 화면이 숫자를 읽지 못한 것이며, 보관함 크기와는 무관했습니다. 자료형을 고쳐 값이 표시되고, 불러오지 못하면 이유와 다시 시도 버튼을 보여 줍니다. 창을 연 채 목록이 새로 고쳐져도 요청이 사라지지 않습니다.
- **통계 창 배치**: 기본 크기에서 스크롤 없이 한 화면에 들어옵니다. 작성자와 월별 목록이 남는 높이를 나눠 쓰고, 창이 작을 때만 스크롤합니다. 월별 추이는 최근 달부터 보여 줍니다.
- **중복 검사 기준**: 기본으로 내용이 완전히 같은 파일만 찾습니다. 이전에는 64비트 지각 해시가 4비트 이내인 사진을 모두 묶어 비슷해 보일 뿐인 사진이 섞였습니다. **화질만 다른 사진 포함**을 켜면 크기·화질만 다르게 저장된 같은 사진도 찾되, 화면을 직접 비교해 평균 99% 이상 같고 부분적으로도 다르지 않을 때만 묶습니다(같은 틀에 글자만 다른 그림, 워터마크, 잘라낸 사진은 묶지 않음). 1.6.x가 만든 묶음은 저장된 파일 해시로 다시 계산하며 사진을 다시 읽지 않습니다.
- **중복 묶음 보기**: 중복 사진을 누르면 그리드 대신 묶음마다 한 장의 카드로 보여 줍니다. 남길 사진(즐겨찾기, 그다음 큰 파일)에 ‘남김’, 나머지에 ‘사본’을 표시하고, 묶음의 ‘사본 선택’ 한 번으로 사본만 고릅니다. 사진마다 파일 크기를 함께 보여 줍니다.
- **AI 분류 메뉴**: 필터 안에 있던 AI 자동분류와 분류 필터를 상단 ‘AI 분류’ 메뉴로 옮기고 분류별 사진 수를 표시합니다. 추정·확정·전체 구분은 화면에서 없앴습니다. 가르친 분류는 그대로 저장되고 계속 쓰입니다.
- **범위·끌기 선택**: Shift+클릭으로 마지막으로 누른 사진부터 범위를 선택하고, 마우스로 끌어 사각형에 닿은 사진을 선택합니다. 가장자리에서는 목록이 따라 움직이고 Ctrl을 누르면 기존 선택에 더합니다. 그리드를 끌어서 스크롤하던 동작은 없어졌습니다(휠·스크롤바·키 사용).
- **휠 속도**: 갤러리는 한 칸에 60픽셀(타일 한 줄에 네 칸)에서 타일 높이의 0.6배(최소 120픽셀)로, 계속 굴리면 4배까지 빨라집니다. 설정·기록·통계·드롭다운 등 다른 스크롤 영역도 한 칸 71픽셀에서 120픽셀로 바꾸고 같은 가속을 적용했습니다.
- **시작 창 크기**: 1080×760에서 1280×860으로 키우고, 닫을 때의 크기·위치·최대화 상태로 다시 엽니다. 연결이 끊긴 모니터의 위치는 쓰지 않습니다.
- **저장 못 한 미디어의 미리보기**: 실패했거나 용량 한도를 넘은 미디어는 파일이 없어 목록에 그림이 없었습니다. 저장 중 그 미디어의 작은 그림 한 장(영상은 대표 장면)을 X의 이미지 서버에서 받아 이 PC에 보관합니다. 전체 목록 다시 확인은 모든 좋아요를 다시 지나가므로 비어 있던 항목이 채워집니다. 이미지 서버 한 곳에 미디어당 1회, 256KB 이하로만 요청하며 저장 결과에는 영향을 주지 않습니다.
- **미리보기에서 옮긴 뒤 미리보기가 다시 닫히던 경우**: 1.6.9부터 미리보기에서 사진을 휴지통으로 옮기면 다음 사진의 미리보기로 돌아오지만, 드물게 바로 닫혔습니다. 다음 사진을 여는 일을 그리드의 화면 갱신에 맡겨 둔 사이에 작성자·태그 개수 갱신이 도착하면 ‘열린 사진 없음’으로 보고 닫은 것입니다. 이제 옮기는 즉시 그 자리의 사진을 엽니다. 1.6.10 검증에서 원인을 찾지 못했던 장면 테스트 중단이 이 문제였습니다.
- **기능 연동 점검**: 기능을 바꿀 때 함께 확인할 기존 기능의 짝을 개발 안내에 적고 이번 변경에 적용했습니다(통계의 중복·AI 수치, AI 메뉴 개수 갱신, 중복 보기에서의 삭제·즐겨찾기 반영, 새 스크롤 영역의 휠 처리).

## 1.6.10 — 2026-11-12

- **1.6.9의 변경에 저장소의 보안 수정을 더한 배포판**: 1.6.9 태그를 만든 뒤, 같은 날 저장소에 먼저 병합되어 있던 브라우저 연결 수정이 빠진 것을 확인했습니다. 1.6.9는 배포하지 않았고, 이 버전이 아래 1.6.9의 변경 전부와 그 수정을 함께 담습니다.
- **브라우저 연결 값 검사**: 확장이 보내는 암호화된 값의 Base64URL 문자 검사를 정규식 대신 길이가 제한된 문자 집합 검사로 바꿨습니다(코드 검사 경고 대응). 받아들이는 값과 거부하는 값은 이전과 같습니다.

## 1.6.9 — 2026-11-12

배포하지 않은 버전입니다(태그만 있음). 아래 변경은 1.6.10에 들어 있습니다.

- **휴지통으로 옮긴 뒤 갤러리가 맨 위로 돌아가던 문제**: 사진을 휴지통으로 옮기면 목록 전체를 다시 읽어 스크롤이 처음으로 돌아갔습니다. 이제 옮긴 타일만 빠지고 보던 위치가 유지되며, 그 자리로 온 다음 타일이 선택됩니다. 다음 페이지는 마지막으로 보인 사진 뒤에서 이어집니다. 옮기지 못한 파일이 있을 때, 중복 사진만 보는 중일 때, 선택이 32곳을 넘게 흩어져 있을 때는 이전처럼 목록을 다시 읽습니다.
- **미리보기에서 정리 이어가기**: 미리보기에서 Delete 키나 휴지통으로를 눌러 옮기면 다음 사진의 미리보기로 돌아옵니다. 확인창에서 취소하면 보던 사진으로 돌아옵니다.
- **AI 자동분류·중복 검사·분류 가르치기가 끝날 때 보던 화면 유지**: 작업이 끝날 때마다 목록을 처음부터 다시 읽어 스크롤 위치가 사라지고 열어 둔 미리보기가 닫혔습니다. 이제 결과에 따라 목록이 달라지는 필터(AI 분류 필터, 중복 사진 보기)를 켜 둔 때만 다시 읽습니다. 미리보기에서 맞아요·분류 고치기를 눌러도 미리보기는 열린 채 분류 표시만 바뀝니다.
- **검사 중에 연 파일 없는 항목**: 자동분류나 중복 검사가 도는 동안 파일이 없는 항목을 열면 ‘미리보기 없음’ 안내 대신 불러오는 표시가 검사 내내 돌았습니다. 이제 바로 안내와 이유를 보여 줍니다.
- **즐겨찾기 저장 실패 안내**: 저장에 실패했는데도 ‘즐겨찾기에서 제외했습니다’가 함께 나왔습니다. 실패하면 실패 안내만 표시합니다.
- **글자 단축키와 목록**: 작성자·정렬 같은 목록에 포커스가 있거나 목록이 열려 있을 때 D·B·S·F를 누르면 목록에서 고르는 대신 필터가 바뀌었습니다. 이제 그동안에는 목록이 글자를 받습니다.
- **단축키 안내**: 갤러리 상단의 단축키 버튼이나 F1로 갤러리·미리보기 단축키 목록을 봅니다.
- **썸네일 크기 기억**: 작게·보통·크게 선택을 다음 실행에도 유지합니다. 저장 중에도 바꿀 수 있습니다. 설정 파일에 값 하나를 더하며 기록 DB는 바꾸지 않습니다.
- **기록 열기 속도**: 기록을 열 때마다 이전 이름의 기록 파일 후보를 하나씩 링크 검사했습니다. 존재하지 않는 이름은 먼저 건너뛰고, 존재하는 파일의 검사는 그대로 둡니다. 기록 20,000건의 합성 보관함에서 기록 열기는 중앙값 26.65ms에서 8.47ms로, 즐겨찾기 전환은 30.79ms에서 12.35ms로 줄었습니다.
- **썸네일 채우기 속도**: 썸네일 디코딩 작업을 2개 고정에서 논리 코어의 절반(2~4개)으로 바꿨습니다. 12코어 PC에서 1,200만 화소 JPEG 48장이 준비되는 시간은 중앙값 1,182ms에서 612ms로 줄었습니다. 4코어 이하 PC는 이전과 같습니다.
- **사용 안내의 버전**: 1.6.7·1.6.8 ZIP의 사용안내.txt가 1.6.6 폴더와 실행 파일 이름을 안내했습니다. 안내를 고치고, 패키징이 README·사용 안내·개발 안내·변경 사항의 버전을 제품 버전과 대조해 다르면 ZIP을 만들지 않게 했습니다.
- **앱을 닫을 때**: AI 태그 초기화 확인창, 분류 가르치기 창, 단축키 안내도 함께 닫습니다.

## 1.6.8 — 2026-11-11

- **AI 자동분류 안전한 중단(취소) 및 리소스 즉시 회수 지원**:
  - `scan_ai_tags`에 취소 메커니즘(`_ai_cancel`, `cancelAiScan`, `ScanCancelled`)을 도입하여, 사진 확인·임베딩 복원·배치 추론 도중 사용자가 원클릭으로 안전하게 분류를 멈출 수 있도록 개선했습니다.
  - 분류 중단 시 이미 처리된 배치의 라벨과 임베딩은 데이터베이스에 온전히 보존되며, 약 90MB의 ONNX 런타임 세션 메모리를 즉시 회수합니다.
  - 상단 작업 진행 표시줄 옆에 `분류 중단` 버튼을 추가해 진행 중 상태를 직관적으로 제어할 수 있습니다.
- **중복 사본 식별 및 클러스터링 알고리즘 쿼리 최적화**:
  - `HistoryStore.duplicate_copy_identities()`의 쿼리에 `ORDER BY h.cluster_id ASC, favorite DESC, h.filesize DESC, h.tweet_id DESC, h.num DESC`를 적용하여, 파이썬 레벨의 중간 리스트 버퍼링과 매 클러스터 정렬 람다 오버헤드를 완전히 제거하고 O(N) 단일 패스 스트리밍으로 사본을 추출하도록 최적화했습니다.
  - `cluster_duplicates`의 다중 비트 슬라이스 버킷 비교 루프에서 동일한 해시 쌍(`v1 == v2`)을 즉시 건너뛰도록 하여 불필요한 XOR 및 비트 카운팅 연산을 방지했습니다.
- **갤러리 및 미리보기 단축키 UX 편의성 대폭 확장**:
  - **B 키**: 갤러리 화면에서 **★ 즐겨찾기 필터**를 즉시 토글하여 즐겨찾기 미디어만 모아볼 수 있습니다.
  - **S 키**: 갤러리 화면에서 라이브러리 **통계 요약 대화상자**를 단축키로 즉시 호출합니다.
  - **Delete 키**: **미리보기 대화상자**에서 사진이나 영상을 감상하는 중에도 `Delete` 키를 누르면 바로 휴지통 이동 확인창이 열려 간편하게 정리할 수 있습니다.

## 1.6.7 — 2026-11-10

- **중복 클러스터링 알고리즘 및 쿼리 최적화**:
  - `cluster_duplicates`의 비둘기집 원리 버킷 비교 루프에서 이미 같은 클러스터로 묶인 쌍의 불필요한 해밍 거리 연산을 즉시 건너뛰도록 개선(`find(idx1) == find(idx2)` 스킵).
  - 클러스터 내 대표(primary) 이미지 선정 시 `(favorite, filesize, tweet_id, num)` 정렬 키를 일관되게 적용해 100% 결정론적이고 안정적인 원본 보존을 보장합니다.
  - `duplicate_copy_identities`의 행별 `EXISTS` 상관 서브쿼리를 `LEFT JOIN favorites` 단일 쿼리로 최적화하여 대규모 중복 조회 시의 데이터베이스 오버헤드를 줄였습니다.
  - `save_clusters`의 청크 분할 루프를 단일 `executemany` 배치 처리로 간결화하고 성능을 높였습니다.
- **통계 요약 대화상자 중복 사진 카드 및 즉시 이동 UX**:
  - 통계 요약(`StatisticsDialog`) 상단 카드에 **중복 사진** 현황 카드를 추가하고, `duplicates > 0`일 때 클릭 한 번으로 갤러리 중복 사진 모아보기로 즉시 전환할 수 있습니다.
  - 창 크기에 따라 5개 요약 카드가 자연스럽게 재배치되도록 반응형 그리드 레이아웃을 정돈했습니다.
- **갤러리 조작성 및 단축키 편의성 강화**:
  - `중복 사진` 필터 버튼에 현재 감지된 중복 개수 배지(`중복 사진 (N)` / `중복 해제 (N)`)를 표시하여 보관함의 중복 파일 존재 여부를 직관적으로 파악할 수 있습니다.
  - 갤러리 단축키를 추가했습니다:
    - **Ctrl+A**: 현재 화면에 로드된 사진 일괄 선택 (`selectLoaded`).
    - **Esc**: 선택된 사진 전체 선택 해제 (`clearSelection`).
    - **D**: 갤러리 화면에서 중복 사진 필터 빠른 토글.

## 1.6.6 — 2026-11-10

- **중복 검사 정확성과 데이터 무결성**: 크기뿐 아니라 파일 식별자·수정 시각까지 비교해 캐시를 재사용합니다. 같은 크기의 사진 교체, 읽는 도중 파일 변경, 읽을 수 없게 된 파일의 오래된 해시를 처리합니다. 구버전 카탈로그는 자동으로 열 수 있으며 최초 검사에서 기존 해시를 다시 확인합니다.
- **중복 묶음 저장과 폴더 병합**: 묶음 교체를 한 트랜잭션으로 처리해 실패 시 이전 결과를 복원합니다. 다른 폴더의 같은 묶음 번호가 합쳐지는 오류를 막으며, 병합 후에는 중복 검사를 다시 실행해 사본 목록을 갱신합니다.
- **검사 성능·메모리·중단**: dHash 방향 보정을 흑백 변환 뒤 수행해 큰 컬러 이미지의 중간 복사 메모리를 줄였습니다. 파일이 읽는 중 커져도 해시 입력을 64MiB로 제한하고 잘못된 지각 해시를 비교에서 제외합니다. 검사 중단과 파일 확인·사진 비교 단계 표시를 추가했습니다.
- **선택·즐겨찾기 UX**: 사본 선택은 현재 불러온 항목 중 새로 추가한 개수를 알리고 기존 선택과 합쳐 2,000개로 제한합니다. 즐겨찾기 저장 실패 시 기존 별 표시를 유지하고 재시도를 안내합니다. 빈 목록 안내는 작은 창에서 줄바꿈되며 검사 중에는 진행 중임을 안내합니다.

## 1.6.5 — 2026-11-10

- **대규모 유사 이미지 클러스터링 및 중복 스캔 고속화**:
  - 64비트 dHash 거리 비교(`max_distance <= 7`)에 비둘기집 원리(Pigeonhole Principle) 기반 다중 비트 슬라이스 버킷 인덱싱을 도입해, 20,050건의 고유 해시 클러스터링 시간을 기존 약 15~20초에서 약 68ms로 단축했습니다(100% 동일한 클러스터 결과 보장).
  - 신규 사진 해시 계산 시 파일 열기·검증을 단일 패스(`compute_image_hashes`)로 통합하고, 스캔 완료 시 SQLite 전체 해시 테이블 재조회를 제거하여 디스크 I/O를 줄였습니다.
- **중복 사본 삭제 후 상태 및 배지 자동 동기화**:
  - 중복 묶음(`cluster_id > 0`)에서 사본이 삭제되어 원본 1장만 남은 경우, 재검사 없이도 즉시 중복 목록과 중복 개수(`duplicate_counts`)에서 제외되도록 SQL 조건을 개선했습니다.
  - 보관함을 열거나 새로 고침할 때 저장된 중복 개수를 비동기로 불러와 앱 재시작 후에도 `중복 보기 (N)` 배지와 `사본 일괄 선택` 버튼이 즉시 활성화됩니다.
- **AI 자동분류·가르치기 DB 일괄 처리 및 스캔 최적화**:
  - `replace_estimated_labels`와 `set_taught_categories`를 `executemany` 일괄 트랜잭션으로 전환하고, 스캔 중 가르친 사진의 새 임베딩이 추가되지 않은 경우 불필요한 전체 이웃 재전파(`_propagate_neighbors`)를 생략했습니다.
  - 파일 휴지통 이동 시 `ai_unreadable` 테이블의 잔여 기록도 함께 정리하며, `ai_tag_stats`가 삭제된 파일을 제외하고 확정(`confirmed`) 분류를 포함하도록 정확도를 높였습니다.
- **갤러리 AI 분류 필터·통계 대화상자·모달 UX 개선**:
  - 갤러리 AI 분류 드롭다운에 카테고리별 `· 전체`(추정+확정 통합) 옵션을 추가하고, `AI 태그 초기화` 시 추정(`ai`) 필터가 켜져 있으면 자동으로 해제합니다.
  - 통계 요약 대화상자에 **AI 분류 현황** 및 **상위 내 태그** 카드를 추가하여 클릭 한 번으로 해당 분류·태그 모아보기로 이동할 수 있도록 개선했습니다.
  - `aiClearConfirm`, `teachPopup`이 열려 있을 때 배경 단축키·휠 동작이 가로채지지 않도록 `modalOpen` 상태를 보강하고, 썸네일 캐시 다중 조회(`get_many`, `stored`)를 단일 배치 쿼리로 최적화했습니다.

## 1.6.4 — 2026-11-10

- **AI 분류 진행이 마지막까지 0으로 보이던 문제**: 16장 묶음이 끝나는 위치와 8장마다 갱신하던 조건이 겹치지 않아, 저장은 되고 화면 건수만 마지막 사진 전까지 0이었습니다. 이제 묶음이 끝날 때마다 `처리한 장수 / 전체`를 갱신하고, 파일을 확인하는 동안에는 막대가 움직입니다. 완료 문구는 확인한 장수와 태그를 붙인 장수를 구분합니다.
- **지운 AI 태그의 재분류**: 태그만 지워도 특징값은 남습니다. 다시 분류하면 비전 모델을 열지 않고 그 특징값으로 라벨을 복원합니다. 사용자가 태그에서 뺀 사진과 직접 가르친 사진은 그대로 둡니다.
- **가르치지 않은 보관함의 메모리**: 분류 점수를 매길 때 배운 예제가 없으면 특징값 전체를 읽지 않습니다. 합성 4,000장에서 특징값을 읽는 조회는 중앙값 25.34ms, 태그와 가르침만 읽는 조회는 0.016ms였습니다. 비슷한 사진에 분류를 퍼뜨릴 때도 예제가 없으면 바로 끝납니다.
- **배운 분류의 일괄 비교**: 사진마다 따로 곱하던 이웃 비교를 분류별로 한 번에 계산합니다. 합성 4,000장·가르친 분류 2개에서 한 장씩 비교는 중앙값 25.48ms, 일괄 비교는 3.34ms였습니다.
- **열 수 없는 사진**: 손상되었거나 용량·화소 한계를 넘는 파일은 크기와 수정 시각을 기억하고, 그 값이 같으면 다음 자동분류에서 다시 열지 않습니다. 파일이 잠겨 있거나 없으면 다음 실행에서 다시 시도합니다.
- **분류 가르치기**: 선택한 사진만 조회합니다. 보관함 전체를 읽지 않으며, 저장 건수가 진행 막대에 올라갑니다. 특징을 만들지 못한 장은 완료 문구에 빠졌다고 적습니다.
- **작업이 실패하면 성공처럼 보이지 않음**: 중복 검사나 AI 태그 초기화가 예외로 끝나면 실패 문구를 보여주고, 이전 중복 개수와 화면을 바꾸지 않습니다. 자동분류·초기화·가르치기 중에는 태그 수정이 거부됩니다.
- **폴더 병합과 기록 복구**: AI 특징값, 가르친 분류, 열 수 없는 파일 기록을 함께 옮깁니다. 더 나중에 저장된 특징값과 가르침이 남습니다.
- **갤러리 페이지의 즐겨찾기**: 페이지에 나온 항목만 즐겨찾기인지 확인합니다. 즐겨찾기 4,000개 중 80장을 고르는 조회는 중앙값 4.72ms에서 0.19ms로 줄었습니다.

## 1.6.3 — 2026-11-10

- **AI 분류 실패가 사진을 다시 분류하지 않던 문제**: 추론이 한 묶음에서 실패하면 빈 분류 기록을 남기지 않습니다. 이미 분류된 사진은 유지되고, 다시 실행하면 남은 사진부터 이어집니다. 엔진을 시작하지 못하거나 저장 폴더를 읽지 못하면 완료된 것처럼 보이지 않습니다.
- **사본 일괄 선택의 UI 멈춤**: 마지막 중복 검사에서 저장한 묶음을 읽어, 즐겨찾기 또는 더 큰 파일 한 장만 남기고 사본을 고릅니다. 갤러리 화면에서 전체 해시를 다시 비교하지 않습니다. 아직 검사하지 않았으면 먼저 중복 검사를 실행하면 됩니다.
- **중복 필터·개수 조회**: 이미 묶음 번호가 있는 사진은 같은 해시 전체를 다시 찾지 않습니다. 묶음 번호가 없는 예전 기록은 이전과 같이 같은 파일 해시로 찾습니다.
- **태그 목록과 입력**: 파일이 없는 항목의 태그는 ‘내 태그’ 목록에 남지 않습니다. 태그에 섞인 제어 문자는 저장하지 않습니다. 해시태그 필터의 빈 상태는 ‘해시태그’로 표시해 내 태그와 구분합니다.
- **통계 창과 AI 태그 초기화**: 좁은 창에서는 통계 카드와 작성자·월별 목록이 잘리지 않게 줄바꿈되고, 내용이 길면 스크롤됩니다. 월별 막대는 앱의 빨간색을 사용합니다. AI 태그 초기화는 확인 후에만 실행되며, 직접 추가한 태그와 사진 파일은 지우지 않습니다.

## 1.6.2 — 2026-11-10

- **기록 DB 병합 호환성 및 AI 자동분류 안정성 보강**:
  - 1.5.2·1.5.3에서 생성되어 `media_tags`에 `source` 열이 없는 두 카탈로그를 병합할 때 `source` 열을 자동으로 추가하도록 수정하고, 사용자 태그(`source='user'`)가 AI 태그(`source='ai'`)로 덮어써지지 않도록 보존 로직을 강화했습니다.
  - AI 자동분류 모델 준비 실패나 세션 초기화 실패 시 성공 메시지로 오인되지 않도록 명확한 안내 문구를 표시하고, 최초 모델 다운로드 시 실시간 다운로드 용량(MB)을 상태 표시줄에 안내합니다.
  - 배포 패키징(`tools/package_release.py`)의 의존성 목록에 `onnxruntime`, `numpy`를 추가하여 라이선스 메타데이터 및 빌드 입력 스냅샷 검증에 완전히 포함되도록 보강했습니다.
- **성능 및 메모리 사용량 최적화**:
  - **통계 요약 조회 시 이중 테이블 스캔 및 디스크 `stat()` 루프 제거**: `LibraryRepository.overview()`가 `store.overview(verify_files=False, top=10, include_missing=False)`의 단일 스냅샷 통계를 그대로 재사용하도록 개선하여, 불필요한 `store.statistics(verify_files=True)` 재호출과 전체 파일 디스크 `os.stat()` 조회, 누락 파일 조인을 제거했습니다.
  - **추가 분류 대상이 없을 때 89MB ONNX 세션 로드 생략**: `scan_ai_tags()`에서 미분류 사진 레코드와 실제 파일 존재 여부를 먼저 확인하여, 새로 분류할 사진이 0장일 때는 약 90MB의 ONNX 런타임 세션을 메모리에 올리지 않고 즉시 완료되도록 최적화했습니다.
- **UI/UX 및 조작 편의성 개선**:
  - **미리보기 태그 입력창 포커스 중 단축키 가로채기 수정**: 미리보기의 `새 태그` 입력란(`inlineTagField`)에 포커스가 있을 때 `Left`/`Right`(이전·다음 이동), `F`(즐겨찾기), `+`/`=`/`-`/`0`/`1`(확대·축소), `M`(음소거) 단축키가 가로채지 않도록 수정하여 모든 글자와 방향키로 태그를 자연스럽게 편집할 수 있습니다.
  - **태그 입력 검증·단축키 및 드롭다운 즉시 동기화**: 인라인 태그 입력란과 일괄 태그 추가 팝업에 50자 길이 제한, `#`만 입력한 빈 태그 방지, `Esc` 포커스 해제, 미디어 이동 시 입력창 초기화를 적용하고, 태그 삭제 및 AI 태그 초기화 시 '내 태그' 드롭다운 목록과 활성 태그 필터가 즉시 동기화되도록 개선했습니다.
  - **통계 대화상자 레이아웃 및 시그널 정리**: 통계 대화상자의 작성자 '모아보기' 버튼을 명시적 `authorSelected` 시그널로 연결하고, 창 크기 변경 시 레이아웃 동기화(`syncContent`)와 스크롤바 여백 처리를 보강했습니다.

## 1.6.1 — 2026-11-10

- **AI CLIP 모델 다운로드·검증 안정성 및 보안 강화**:
  - 배포 빌드(PyInstaller frozen 환경)에서 `tools` 패키지 참조 없이 `luvbox.clip_classifier` 내부에서 온디맨드 모델 다운로드가 완결되도록 통합하고, Windows에서 임시 파일 핸들을 완전히 닫고 `os.fsync` 한 뒤 원자적 교체(`os.replace`)하도록 수정했습니다.
  - 모델 다운로드 시 HTTPS 전용 리다이렉트 검증(`_HttpsOnlyRedirectHandler`)과 경로 내 심볼릭 링크·정션 차단(`_ensure_safe_parent_dirs`, `_safe_local_file`)을 적용했습니다.
- **성능 및 메모리 사용량 최적화**:
  - **89MB 모델 SHA-256 중복 해싱 제거**: 배치 추론마다 89MB 모델 파일 전체를 다시 해싱하던 병목을 파일 시그니처(`경로, 크기, 수정시각`) 캐시로 대체하여 O(1)에 검증하도록 개선했습니다.
  - **이미지 전처리 단일 패스화 (약 47% 속도 향상 및 메모리 절감)**: 세로로 긴 웹툰·만화 이미지 등에서 전체 해상도 리사이즈 후 크롭하던 2단계를 중앙 정사각형 영역 단일 패스 `box` 리사이즈 및 인플레이스 정규화로 교체하여 전처리 속도를 약 47% 단축하고 피크 메모리 할당을 최소화했습니다.
  - **ONNX 세션 메모리 즉시 회수**: CPU 메모리 아레나 누적을 비활성화(`enable_cpu_mem_arena = False`)하고 분류 작업 종료 시 `release_session()`으로 약 90MB의 ONNX 세션을 즉시 해제합니다.
  - **미분류(저신뢰도) 및 사용자 삭제 AI 태그 재추론 방지**: 신뢰도 임계값 미달 사진이나 사용자가 수동 삭제한 AI 태그에 빈 AI 센티넬을 기록하여 다음 증분 분류 시 불필요한 재추론과 삭제된 AI 태그 재부착을 방지했습니다.
- **태그 추가 버그 수정 및 UI/UX 개선**:
  - 카탈로그에서 불러온 태그 목록(`dict`)과 신규 추가 태그(`str`)가 섞여 정렬 시 `TypeError`가 발생하던 문제를 수정하고, 다중 선택 일괄 태그 추가를 단일 SQLite 트랜잭션(`add_tags_batch`)으로 처리하도록 개선했습니다.
  - 갤러리 상세 필터에 **'AI 태그 초기화'** 버튼을 추가하여 수동 태그는 유지한 채 AI 자동분류 태그만 원클릭으로 초기화할 수 있도록 개선했습니다.
  - 미리보기 대화상자의 AI 태그 배지를 기본 폰트에서도 깨짐 없이 선명하게 표시되는 `AI · #태그` 형식으로 다듬고 해시태그 칩 툴팁을 보강했습니다.

## 1.6.0 — 2026-11-10

- **로컬 AI CLIP Zero-shot 자동 이미지 분류 엔진**:
  - `Xenova/clip-vit-base-patch32` INT8 경량 ONNX Vision Transformer 모델을 활용해 외부 네트워크 통신 없이 100% 로컬 환경에서 라이브러리 사진을 자동 분류합니다.
  - 카테고리 텍스트 프롬프트 앙상블 임베딩(5개 분류군 × 512차원)을 모듈 내에 사전 계산·내장하여 토크나이저 및 텍스트 모델 의존성을 제거하고 런타임 오버헤드를 최소화했습니다.
  - 5개 핵심 분류 지원: `#일러스트`, `#인물`, `#동물`, `#짤·텍스트`, `#풍경·배경`.
  - 오분류 방지 신뢰도 임계값(기본 45%) 검증, EXIF 회전 보정, 64MiB/6,000만 화소 안전 가드를 적용했습니다.
- **갤러리 UI 연동 및 실시간 분류 진행률**:
  - 갤러리 상세 필터 바에 **'AI 자동분류'** 버튼을 추가하고 백그라운드 스레드에서 비동기 처리하며 실시간 진행률(건수 및 프로그레스 바)을 표시합니다.
  - 분류 완료 시 **'내 태그' 드롭다운(`userTagFilter`)** 에 자동 분류된 태그가 즉시 등록되어 원클릭 필터링이 가능합니다.
  - 미리보기 대화상자의 태그 칩에 AI 분류 태그 전용 스타일(✨ 배지 및 블루 톤 칩)과 툴팁을 추가하고 클릭 필터링 및 개별 삭제(×)를 지원합니다.
- **카탈로그 DB 증분 분류 및 사용자 태그 분리 보존**:
  - `media_tags`의 `source='ai'`와 `source='user'`를 엄격히 분리하여 사용자가 직접 부여한 태그는 그대로 보존하면서 아직 분류되지 않은 사진만 빠르게 증분 분류하도록 최적화했습니다.
  - AI 태그 일괄 초기화(`clear_ai_tags`) 및 카테고리별 통계 집계(`ai_tag_stats`)를 제공합니다.
- **CLI 벤치마크 및 검증 도구 (`tools/bench_clip.py`)**:
  - 라이브러리 이미지의 추론 속도(초당 매수), 지연 시간(ms/장), 카테고리별 분포 리포트 및 카탈로그 태그 일괄 반영(`--apply-tags`), 태그 초기화(`--clear-tags`), 통계 확인(`--stats`)을 지원합니다.
- **온디맨드 모델 다운로드 및 무결성 검증 (`tools/clip/download.py`)**:
  - 최초 실행 시 온디맨드 다운로드와 SHA-256 해시 검증(`583fd1110a...`), 임시 파일 원자적 교체로 모델 무결성을 보장합니다.

## 1.5.3 — 2026-11-10

- **중복 이미지 스캔 쿼리 최적화 및 1만 장 제한 해제**: 기존 `store.records(limit=10000)`의 1만 장 상한 및 불필요한 테이블 조인(`likes`, `tweets`, `media_tags`)을 걷어내고, 경량 전용 조회 메서드(`photo_records_for_scan()`)를 도입하여 수만 장 이상의 대규모 라이브러리에서도 모든 사진을 빠르고 누락 없이 검사하도록 개선했습니다.
- **유사 이미지 클러스터링 고속화 (4배 이상 속도 향상)**: 64비트 dHash 거리 비교 시 해시 문자열 파싱을 루프 전에 정수형으로 일괄 변환하여, Python 3.12 네이티브 `bit_count()` 기반 비트 연산으로 O(N²) 구간의 연산 속도를 4배 이상 최적화했습니다.
- **클러스터 저장 트랜잭션 배치 분할**: 대규모 중복 탐지 시 수만 개의 cluster_id를 한 번에 업데이트하지 않고 1,000개 단위 청크로 분할하여 SQLite 락 대기 및 메모리 사용량을 최소화했습니다.
- **일괄 태그 추가 및 태그 삭제 UX 개선**: 다중 선택 일괄 태그 팝업에 `Esc` 및 외부 클릭 닫기(`closePolicy`)와 자동 포커스(`forceActiveFocus`)를 적용하여 팝업이 뜨자마자 키보드로 태그를 입력할 수 있도록 개선했습니다. 미리보기의 태그 삭제(×) 버튼 터치 영역을 확대하여 오작동을 방지했습니다.
- **통계 대화상자 반응형 레이아웃 보강**: 최소 창 크기에서도 통계 요약 카드 텍스트가 잘리지 않도록 줄임표(elide) 처리를 적용하고, 월별 추이 건수 레이블의 최소 폭을 확보해 수만 건 이상의 통계 수치도 온전히 표시됩니다.

## 1.5.2 — 2026-11-09

- **사용자 커스텀 태그(컬렉션) UI 연결**: 갤러리 상세 필터에 '내 태그' 드롭다운을 추가해 직접 붙인 태그별로 미디어를 모아볼 수 있습니다. 미리보기 화면에서 태그 칩을 확인하고 즉시 추가·삭제할 수 있으며, 다중 선택 모드에서 여러 항목에 태그를 일괄 추가할 수 있습니다.
- **라이브러리 통계 요약 대화상자**: 상단 툴바에 '통계' 버튼을 추가하여 전체 미디어 개수(사진·동영상·GIF 세부 분류), 총 저장 용량(MB/GB 자동 포맷), 저장된 트윗 수, 상위 작성자 TOP 10(원클릭 작성자 모아보기 지원), 월별 저장 추이 바 차트를 한눈에 볼 수 있습니다.
- **미리보기 메타데이터 표시 및 원클릭 필터 연동**: 미리보기 상단에 원본 해상도(가로×세로 px)와 포맷된 파일 크기를 상세히 표시합니다. 작성자 아이디(@handle)와 해시태그(#hashtag), 커스텀 태그(#tag)를 클릭하면 해당 필터가 갤러리에 즉시 적용되고 미리보기가 닫혀 원클릭으로 탐색할 수 있습니다.
- **유사 이미지(리사이즈·재압축 사본) 탐지 및 실시간 진행률**: 64비트 dHash 거리(Hamming distance ≤ 4) 기반 클러스터링으로 해상도가 다르거나 재압축된 유사 이미지 사본을 탐지하고 cluster_id로 영구 인덱싱합니다. 중복 검사 진행 상황(현재/전체 건수 및 프로그레스 바)이 갤러리에 실시간으로 표시됩니다.

## 1.5.1 — 2026-11-09

- **이전 버전 기록 DB 호환성 및 데이터 보존 보강**: 1.4.9 이하 버전에서 만든 카탈로그를 열거나 병합할 때 `tweets.hashtags` 컬럼을 자동으로 추가하고 기존 게시물 본문에서 해시태그를 추출해 채웁니다. 읽기 전용 조회(`_ReadOnlyHistory`), 폴더 간 기록 병합(`_merge_history`), 손상 기록 복구(`rebuild_history`)에서도 즐겨찾기·태그·이미지 해시가 누락 없이 유지됩니다.
- **중복 사진 검사 안정성·보안 및 사본 선택 개선**: 중복 해시 계산 시 심볼릭 링크·정션·클라우드 전용 파일을 제외하고 64MiB/6,000만 화소 제한과 EXIF 회전 보정을 적용했습니다. 3장 이상 중복 그룹과 즐겨찾기 우선 보존을 지원하며, 삭제된 파일이나 빈 해시가 중복으로 잡히지 않도록 개선했습니다.
- **갤러리 필터 및 즐겨찾기 UI/UX 개선**: 해시태그 필터가 부분 문자열이 아닌 정확한 해시태그 단위로 일치하도록 개선하고, 필터 초기화 시 즐겨찾기·중복 사진 토글 버튼 상태가 항상 동기화되도록 수정했습니다. 썸네일 우측 상단 즐겨찾기(★) 버튼의 시인성과 단축키(**F**) 동작, 빈 화면 안내 문구, 툴팁을 다듬었습니다.

## 1.5.0 — 2026-11-09

- **해시태그 필터**: 갤러리 상세 필터에 해시태그 드롭다운 목록을 추가하여 트윗 본문의 해시태그별로 미디어를 모아볼 수 있습니다.
- **즐겨찾기(Favorites) 기능**: 마음에 드는 사진과 영상을 즐겨찾기로 지정할 수 있습니다. 갤러리와 미리보기에서 단축키 **F**로 즉시 전환할 수 있으며, 갤러리 상단 **★ 즐겨찾기** 버튼으로 모아볼 수 있고 썸네일에 별표 배지가 표시됩니다.
- **중복 이미지 검사 및 사본 정리**: 64비트 dHash(차이 해시)와 파일 해시를 사용해 동일하거나 유사한 중복 이미지를 자동 탐지합니다. **중복 사진** 필터와 **사본 일괄 선택**을 통해 중복 사본만 골라 휴지통으로 안전하게 정리할 수 있습니다.

## 1.4.9 — 2026-11-06

- 갤러리 검색창이 비어 있을 때 **Esc**를 누르면 포커스가 즉시 갤러리 목록으로 이동해 바로 방향키로 탐색할 수 있습니다.
- 저장 전 확인창에서 동영상을 미리 볼 때도 갤러리 미리보기와 같이 **M** / **Shift+M** 단축키로 소리를 켜고 끌 수 있으며, **더보기** 메뉴 항목을 다크 테마에 맞춰 정리했습니다.
- 미리보기의 확대·축소·화면 맞춤·원본 100%·이전·다음 버튼에 키보드 단축키 안내 툴팁을 더하고, 날짜 필터의 지우기(×) 영역에 마우스를 올렸을 때 강조 표시를 추가했습니다.

## 1.4.8 — 2026-11-05

- 갤러리 위쪽 도구 줄은 사진 개수가 길어지거나 다음 페이지를 불러오는 중 표시가 나타나고 사라질 때 다시 배치됩니다. 개수와 종류·정렬·새로고침이 서로 겹치지 않습니다.
- 미리보기의 GIF는 화면 크기가 한 변이 2,048px를 넘을 때만 긴 변을 2,048px로 줄여 비율을 유지한 채 디코딩합니다. 그보다 작은 GIF는 이전과 같이 원본 크기로 재생합니다. 크기는 파일 앞 10바이트의 화면 정보만 읽고, 그 확인을 위해 픽셀을 풀지 않습니다. 갤러리와 저장 전 확인창이 같은 한도를 씁니다.
- 갤러리를 스크롤해 다음 페이지를 읽어도 작성자 목록을 다시 만들지 않습니다. 작성자 목록과 선택한 작성자는 그 값이 바뀔 때만 갱신됩니다. 여러 장을 선택한 뒤 목록을 움직이면 칸마다 선택 목록 전체를 복사하지 않고, 그 칸이 선택됐는지만 확인합니다.
- 저장하지 못한 미디어의 개수만 바뀔 때는 이미 열어 둔 목록과 미리보기를 다시 만들지 않습니다. 목록 내용이 바뀔 때만 그 페이지를 교체합니다.
- 저장 폴더가 있는 드라이브가 연결되지 않은 상태에서는 그 파일을 지운 것으로 기록하지 않습니다. 드라이브가 다시 연결되면 기존 위치와 중복 방지 기록이 유지됩니다.
- 폴더 경로에 쉼표가 있어도 탐색기에서 그 파일을 선택해 엽니다.
- 저장 전 확인의 **더보기**에서 ‘이 사진 다시 받지 않기’와 ‘이후 모두 자동 저장’이 보이도록 메뉴 너비를 줬습니다. 저장 전체를 멈추는 버튼은 **저장 중단**으로 표시합니다.
- 달력에서 방향키와 Enter로 날짜를 고를 수 있습니다. 실행 기록과 저장하지 못한 미디어에서 Tab으로 이동한 버튼이 화면 안에 보이도록 목록이 따라갑니다.

## 1.4.7 — 2026-11-05

- **저장 못 한 미디어 → 모두 다시 저장**의 개수를 작업 스레드에서 읽습니다. 목록이 여러 페이지일 때 DB 잠금을 기다리느라 화면이 멈추지 않고, 저장 성공·목록 정리·크기 제한 변경 뒤에도 버튼이 최신 목록에 맞춰 갱신됩니다.
- 기록 목록을 빠르게 바꾸는 동안 이전 조회가 실패해도 새 조회의 불러오는 표시나 오류를 덮어쓰지 않습니다.
- 썸네일 캐시에서 이미지가 아닌 값과 256KiB를 넘는 값을 읽기 전에 거릅니다. 손상된 정수 값이 메모리 할당 크기로 해석되거나 큰 BLOB이 그대로 복사되는 문제를 막고, 정상 원본에서 썸네일을 다시 보관할 수 있게 했습니다. 기존 미디어·설정·기록 형식은 유지합니다.

## 1.4.6 — 2026-11-03

- 갤러리 검색창에 검색어가 있을 때 바로 비울 수 있는 지우기 버튼(×)을 추가하고, 패딩을 조정해 글자가 버튼과 겹치지 않도록 했습니다. 검색창에서 Esc를 누르면 검색어가 있을 때 즉시 검색을 초기화하고, 비어 있을 때는 갤러리로 포커스를 넘겨 키보드 조작 편의성을 높였습니다.
- 갤러리 상세보기에서 동영상을 볼 때 **M** 키로 소리를 켜고 끌 수 있는 음소거 단축키를 추가했습니다. 소리 토글 버튼에도 단축키 툴팁을 추가해 키보드만으로도 편리하게 영상을 탐색할 수 있습니다.
- 프로그램 전반의 안정성, 보안, 메모리 누수 및 리소스 상태를 점검하고 전체 회귀 검증을 통과했습니다.

## 1.4.5 — 2026-11-01

- 휴지통으로 옮길 때 **다음 저장에서 다시 받지 않기**를 켜지 않으면, 다음 저장에서 그 파일을 다시 받습니다. 켜 두면 이전처럼 받지 않습니다. 체크를 끄면 그 파일의 중복 방지 기록만 지우고, 다른 위치에 남아 있는 같은 파일은 다시 받지 않습니다. 앱 밖에서 지운 파일은 이전처럼 전체 저장에서 자동으로 다시 받지 않습니다.
- 갤러리를 연 채로 새 파일이 저장돼도, 아래로 스크롤할 때 목록이 ‘불러오지 못했습니다’로 멈추지 않습니다. 이미 보고 있던 순서의 다음 항목을 이어서 보여주고, 방금 저장된 항목은 **새 사진 보기**로 반영합니다.
- 저장·갤러리 탭, 계정·작성자·날짜·설정 선택, 저장하지 못한 미디어의 탭을 누른 뒤에도 강조와 실제 값이 어긋나지 않습니다. 설정 저장이 거절되면 스위치와 목록도 원래 값으로 돌아갑니다.
- 최소 창(680×480)에서 Tab으로 **저장 시작**까지 이동하면 그 버튼이 보이도록 저장 화면이 따라 스크롤합니다. 미리보기의 파일 열기·폴더·휴지통·원문은 짧은 창에서도 사진과 겹치지 않게 아래에 둡니다. 필터나 계정을 바꾸면 열려 있던 미리보기를 닫아, 목록을 다시 읽는 동안 ‘파일을 찾을 수 없습니다’가 나오지 않습니다. 이전·다음으로 옮기는 동안에는 불러오는 표시를 보여 줍니다.
- 클라우드에만 있는 파일은 지운 파일로 안내하지 않고 ‘클라우드에만 있음’으로 구분합니다. 앱이 그 파일을 대신 받지는 않습니다.
- 저장하지 못한 미디어의 **모두 다시 저장**은 지금 보고 있는 페이지가 아니라, 목록 전체에서 다시 받을 수 있는 항목이 있으면 켜집니다.
- 폴더 이름에 쉼표가 있어도 탐색기에서 그 파일을 선택해 엽니다. 자세히 보기로 창이 커질 때는 여러 모니터를 합친 높이가 아니라 지금 화면 안으로만 늘어납니다.
- 저장 위치 확인·기록 복구·예약 확인 창이 열리면 기본 버튼에 포커스가 갑니다. 저장 위치 확인은 Esc로 취소할 수 있습니다.

## 1.4.4 — 2026-11-01

- 갤러리 상단의 개수·정렬·새로고침과 작성자·날짜 필터를 창 너비에 따라 줄이 바뀌도록 바꿨습니다. 넓은 창에서는 필터 입력과 필터 닫기·초기화가 한 줄에 있고, 좁은 창에서는 날짜 범위를 쪼개지 않은 채 다음 줄로 넘어갑니다. 작성자 상자는 내용에 맞춰 180–280px만 쓰며, 가운데를 비우던 여백은 없앴습니다.
- 작성자 목록이 열려 있고 포인터가 그 목록 위에 있으면 휠이 목록을 스크롤합니다. 목록 끝에서도 뒤의 갤러리는 움직이지 않습니다. 포인터가 갤러리에 있으면 이전처럼 갤러리가 스크롤됩니다. 같은 선택 상자를 쓰는 다른 목록도 같고, 닫힌 선택 상자는 휠만으로 값이 바뀌지 않습니다.
- 10월 15일 이전 직접 제외 항목의 썸네일은 복원하지 않았습니다. 그 항목은 이 PC에 미리보기와 원본 파일이 없고, 다시 받으려면 X 요청이 필요합니다.

## 1.4.3 — 2026-11-01

- **실행 기록**과 **저장 못 한 미디어** 창을 키웠습니다. 기본 창(1080×760)에서는 실행 기록이 960×712, 저장 못 한 미디어가 1000×712까지 열리고, 더 큰 화면에서는 960×720과 1000×740을 넘지 않습니다. 오른쪽 아래를 끌어 창 안에서 크기를 바꿀 수 있고, 목록·필터·버튼은 그 너비에 맞춰 늘어납니다. 최소 창(680×480)과 150% 배율에서는 창 밖으로 나가지 않으며, 한 화면에 다 담기지 않는 목록만 스크롤됩니다.
- 직접 제외 목록이 카탈로그의 미디어를 항목마다 처음부터 훑어, 창을 열 때 같은 작업 스레드의 실행 기록 조회까지 기다리게 하던 부분을 고쳤습니다. 제외 개수는 개수만 세고, 화면에는 그 페이지만 저장 방식(폴더 배치)별 기본 키로 읽습니다. 미디어 2만 건·제외 400건에서 한 페이지가 6.45초에서 0.98밀리초로 줄었습니다. 실행 기록 1,000건(약 8–9밀리초)과 저장 못 한 미디어 500건(약 4–6밀리초)은 이미 짧아 조회 방식은 그대로 두었습니다. 목록이 비어 있을 때와 불러오는 중을 문구로 구분합니다.
- 저장 못 한 미디어의 미리보기는 이 PC에 이미 있는 썸네일만 보여 줍니다. 저장 확인에서 ‘저장 안 함’을 고르면 그 파일을 지우기 전에 썸네일을 남겨 두므로, 직접 제외 항목은 그 그림을 표시합니다. 저장에 실패했거나 용량 제한으로 받지 않은 파일은 로컬에 그림이 없고, 목록을 그리려고 X에 추가로 요청하지 않습니다. 그런 항목은 이전처럼 종류 아이콘과 작성자·이유·원문으로 구분합니다.
- 저장 화면에서 **자세히 보기**가 켜진 채 파일이 저장되면, 최근 저장한 파일의 미리보기와 게시물 내용이 잘리지 않도록 창 높이를 그 내용에 맞춥니다. 기본 760에서 이번 확인 화면은 910이 되었고 세로 스크롤은 없어졌습니다. 화면 작업 영역보다 커지지는 않으며, 그때만 저장 화면을 스크롤합니다. 자세히 보기를 끄면 늘리기 전 높이로 돌아갑니다.

## 1.4.2 — 2026-11-01

- **직접 제외**한 미디어는 저장 폴더의 카탈로그에 남습니다. 실패 목록을 지우거나 비우고, 실패·용량 초과 기록이 계정·폴더별 500건을 넘고, 저장 폴더를 옮겨도 제외 항목은 그 목록에서 사라지지 않습니다. 다른 계정의 기록은 건드리지 않습니다.
- 실패·용량 초과 목록의 **목록에서 지우기**와 **목록 비우기**는 그 표시 기록만 지웁니다. 직접 제외 탭의 **제외 해제**는 다음 저장에서 다시 받게 하고, **다시 받기**는 지금 받습니다. 제외를 해제해도 이미 저장한 파일과 카탈로그의 기존 행은 지우지 않습니다.
- 찾은 미디어를 모두 저장하지 못했을 때 ‘저장할 미디어를 찾지 못했습니다’라고 하지 않습니다. 좋아요 목록이 비어 있을 때만 그 안내를 씁니다.

## 1.4.1 — 2026-11-01

- 갤러리 상세보기에서 **이전·다음 버튼이나 좌우 방향키로 동영상으로 이동하면 영상이 보이지 않던 오류**를 고쳤습니다. 더블클릭으로 바로 여는 경로는 미리보기가 닫혀 있다가 열릴 때 한 번에 설정돼 정상이었지만, 열린 상태에서 다른 항목으로 바뀔 때는 파일과 미디어 종류가 한꺼번에 바뀌며 변경 처리기가 아직 갱신되지 않은 ‘영상 여부’ 값을 읽어 플레이어 소스를 비워 두었고, 이후 갱신돼도 아무도 플레이어를 다시 설정하지 않았습니다. 플레이어 소스를 처리기에서 대입하지 않고 상태에서 바로 계산되는 바인딩으로 바꿔 순서와 무관하게 항상 맞도록 했습니다. 사진·GIF·영상 사이의 모든 이동, 연속 전환, 닫고 다시 열기에서 같은 결과입니다.
- 동영상에서 사진·GIF로 이동한 뒤에도 플레이어가 소스 없이 ‘재생 중’ 상태로 남던 문제와, 새 영상을 불러오는 동안 이전 영상의 마지막 화면이 남을 수 있던 문제를 정리했습니다.
- **GIF 미리보기가 원본 가로·세로 비율과 다르게 표시되던 오류**를 고쳤습니다. GIF를 항상 2048×2048 정사각형으로 읽도록 지정해 가로·세로로 긴 GIF가 정사각형 비율로 일그러지고, 작은 GIF도 불필요하게 크게 읽던 것이 원인이었습니다. 원본 크기로 읽도록 해 비율·화질이 유지되며 창 크기를 바꾸거나 이전·다음으로 이동해도 같습니다. 저장 전 확인창의 GIF도 같은 미리보기 구성요소를 쓰므로 함께 바로잡힙니다. 사진과 영상은 같은 점검에서 비율이 이미 맞는 것을 확인했습니다.
- 배포 폴더에서 앱이 읽지 않는 파일을 뺐습니다. 앱은 번역기를 쓰지 않아 Qt 번역 파일 151개(약 8.4MiB)는 열리지 않았고, ExifTool의 HTML 설명서(`html`, 약 8.1MiB)도 태그 읽기·쓰기에 쓰이지 않습니다. Pillow의 AVIF 디코더(`PIL/_avif`, 약 7.5MiB)도 앱의 모든 이미지 열기가 JPEG·PNG·WebP·GIF·BMP를 직접 지정해 쓰이지 않아 뺐습니다(Pillow는 이 모듈이 없어도 정상 동작합니다). 빌드가 번역 파일을 다시 포함하면 패키징을 거부하도록 검사를 추가했습니다. 실행 폴더는 216.7MiB(파일 2,662개)에서 192.8MiB(2,319개)로, 배포 ZIP은 249.3MiB에서 239.7MiB로 줄었습니다(ZIP의 절반 이상은 라이선스 준수를 위해 함께 넣는 Qt 원본 소스라 그대로입니다). 제거한 파일은 원래 읽히지 않았으므로 시작 시간과 메모리는 같습니다.
- 회귀 테스트를 추가했습니다. 실제 창·실제 라이브러리 컨트롤러로 사진·GIF·MP4·영상 사이의 이전·다음·방향키 이동, 빠른 반복 전환, 열기·닫기 반복(파일 해제 포함), 창 크기 변경 후 비율을 확인합니다(`test_qt_preview_media_switch.py`). 수정 전 코드에서는 이 검사가 사용자가 본 증상 그대로 실패합니다.

## 1.4.0 — 2026-11-01

- 상단 ‘관리’ 메뉴와 화면을 없앴습니다. 사용 빈도가 낮은 ‘삭제 이력’·‘통계’ 화면과 관련 코드(카탈로그 전체 사본과 모든 파일 존재 확인을 만들던 조회)를 제거했고, 기존 기록 데이터는 그대로 둡니다. ‘자동 저장’은 **설정 › 고급 › 자동 저장 설정**(저장 화면의 **자동 저장 설정** 버튼도 같은 창을 엽니다)에서, ‘실행 기록’은 **설정 › 고급 › 실행 기록**에서 엽니다.
- 실행 기록을 짧은 카드 목록으로 바꿨습니다. 상태 칩·시각·수동/자동·계정과 ‘저장 · 이미 저장됨 · 저장 못 함’ 개수만 보여 주고, 정상 완료의 반복 안내문은 숨기며 오류·중단 안내와 로그 버튼은 유지합니다. ‘새 실행 기록은 모든 계정 보기’ 스위치를 없애고 모든 계정을 계정 이름과 함께 항상 표시합니다(계정 미선택 때 비어 보이던 문제도 해소). 이전 버전의 카탈로그 실행 기록은 현재 계정 것만 계속 합쳐 보여 줍니다.
- **저장 못 한 미디어**를 추가했습니다. 저장에 실패했거나 크기 제한을 넘어 건너뛴 사진·영상·GIF를 작성자·종류·크기·이유와 함께 한곳에서 보고, 항목별 **다시 저장**·**원문 보기**·**목록에서 지우기**와 **모두 다시 저장**을 쓸 수 있습니다. 직접 ‘저장 안 함’으로 제외한 미디어는 별도 ‘직접 제외’ 탭에 두며 실패로 세지 않고, 이미 저장했거나 중복이라 건너뛴 미디어는 쌓이지 않습니다. 나중에 저장되면 자동으로 사라지고, 계정·저장 폴더별 최대 500건만 보관합니다. 기록은 앱 데이터의 별도 파일(`unsaved.sqlite3`)이며 계정별 저장 기록(카탈로그)의 구조는 바꾸지 않았습니다. 자동 저장(예약) 실행도 같은 목록에 기록합니다. 저장 화면에는 이번 저장의 ‘저장 못 함’ 개수와 남아 있는 미디어 안내(확인 버튼)가 나타나고, 크기 제한 이후 새로 받을 수 있는 항목만 다시 저장하도록 막아 불필요한 X 요청을 보내지 않습니다. 내려받지 못한 파일은 추가 X 요청 없이 미리볼 수 없어 종류 아이콘과 원문 링크로 대신합니다.
- 저장 화면의 ‘건너뜀’을 ‘이미 저장됨’으로 바꿔 중복 건너뜀과 저장 못 한 미디어를 구분하고, 활동 기록부에 `failed_media`(저장 실패 수) 열을 호환 방식으로 추가했습니다. 완료 안내와 다시 받기 안내에서 사라진 ‘사라진 파일’ 탭을 가리키던 문구를 새 위치로 고쳤습니다.
- 갤러리의 ‘여러 개 선택’을 저장 중에도 쓸 수 있게 했습니다. 이전에는 버튼만 막히고 Ctrl+클릭은 동작하던 불일치였고, 선택은 화면 상태일 뿐이라 막을 이유가 없어 **버튼·Ctrl+클릭·Space·불러온 항목 선택** 모두 허용합니다. 휴지통 이동만 작업이 끝난 뒤 가능하며 이유를 선택 줄과 Delete 키 안내로 알려 줍니다.
- 갤러리 작성자·날짜 필터를 즉시 적용으로 바꿨습니다. 작성자를 고르거나 날짜를 고르면 ‘적용’ 단계 없이 결과가 바로 바뀌고 다른 조건(날짜·작성자·기준)은 유지되며 필터 창도 닫히지 않습니다. 시작일을 끝일보다 늦게 고르면 끝일을 함께 옮깁니다. 작성자 목록은 `@이름 · 미디어 12개`로 표시하며 숫자는 그 작성자의 저장된 사진·영상·GIF 수입니다. 닫힌 상태에는 `@이름`만 보이고, 날짜 기준만 바꿀 때는 목록을 다시 불러오지 않습니다. 중복이던 날짜 입력 컴포넌트를 `DateField.qml`로 합쳤습니다.
- 설정 › 고급이 저장 작업 중에도 열리도록 고급 토글과 읽기 전용 기록 버튼을 설정 잠금 밖으로 옮겼습니다(설정 값 변경은 이전처럼 작업 후).

## 1.3.6 — 2026-10-30

- 갤러리 타일, 미디어 미리보기 창, 저장 화면의 자세히 보기 패널에서 파일이 삭제·이동되었거나 미리보기를 읽을 수 없을 때 시각적 플레이스홀더 박스(아이콘·상태 문구·보조 안내)를 일관되게 표시합니다.
- 갤러리 검색·필터 초기화 후에도 실패한 썸네일 알림이 누락되지 않도록 `SafeThumbnailProvider.reset_notifications`의 실패 캐시 정리 동작을 보완했습니다.
- 갤러리의 작성자 필터를 직접 입력창에서 저장된 작성자 목록(`@아이디 (건수)`) 드롭다운으로 변경했습니다. 좁은 창(680×480)에서도 드롭다운 팝업이 최소 240px 폭을 확보해 긴 아이디가 잘리지 않으며, 검색·필터 조건만 바꿀 때는 작성자 전체 집계 쿼리를 반복 실행하지 않도록 최적화했습니다.
- 갤러리의 시작일·종료일 필터를 텍스트 입력창에서 달력 선택 팝업으로 변경했습니다. Tab 포커스 테두리(2px `#ff8791`), 키보드 조작(`Space`/`Enter`로 달력 열기, `Delete`/`Backspace`로 날짜 지우기), 오늘 날짜 강조, 최소 창(680×480) 세로 경계 보정, 필터 접기·초기화·화면 전환 시 팝업 자동 닫기를 지원합니다.
- 관리 화면에서 ‘사라진 파일’ 탭을 제거하고 자동 저장·삭제 이력·통계·실행 기록의 4개 탭 구조로 간소화했습니다.

## 1.3.5 — 2026-10-30

- 관리 화면에서 데이터 탭(사라진 파일·삭제 이력·통계·실행 기록) 조회 중 자동 저장 탭으로 전환하거나 계정을 바꿀 때 조회 대기(`busy`) 상태가 영구 고정되던 경합을 수정했습니다.
- 휴지통 이동 확인창이 열리는 동안 저장 진행 막대가 멈추지 않던 문제와 준비 상태 문구 표시를 바로잡았습니다.
- 저장 화면 카드 간격·여백을 최적화하여 최소 창(680×480)에서 하단 작업 카드가 함께 보이고 기본 창(1080×760)에서 최근 저장한 사진 미리보기가 스크롤 없이 노출되도록 개선했습니다.
- 저장 화면 X 아이디 입력칸에서 `@handle` 형태로 붙여 넣을 때 앞의 `@`를 자동 정리하도록 보완했습니다.
- 갤러리의 작성자·날짜 상세 필터를 한 줄로 통합해 그리드 표시 영역을 72px 넓히고, 날짜 입력칸 폭을 넓혀 자리표시자 잘림을 해소했습니다.
- 갤러리 그리드에서 Space(선택 전환), Delete(선택 항목 휴지통 이동), F5(새로고침) 단축키를 지원하고, 저장 전 확인창에서도 확대·축소(`+`/`=`, `-`, `0`, `1`) 단축키를 지원합니다.
- 관리 화면 헤더를 한 줄로 통합해 모든 탭의 세로 목록 영역을 넓히고, 통계 탭의 불필요한 페이지 이동 바와 가로 스크롤 노출을 제거했습니다.
- 관리 화면 사라진 파일 목록에서 카드 전체 클릭으로 선택을 전환할 수 있게 하고, 선택된 항목의 배경·테두리 강조와 긴 무공백 경로 줄바꿈, ISO 시각의 읽기 쉬운 형식(`YYYY-MM-DD HH:MM:SS`) 표시를 적용했습니다.
- 자동 저장 예약 패널의 실행 시각 입력칸과 작업 버튼 높이를 40px로 통일해 한 줄에 배치하고, Enter 키로 바로 예약 저장 확인을 열 수 있게 했습니다.
- 설정 창 항목을 2열 그리드로 정돈해 기본 창(1080×760)에서 고급 설정을 펼쳐도 스크롤 없이 전체 항목이 한눈에 보이도록 개선하고, X 로그인 연결 창의 기본 높이를 줄여 최소 창(680×480)에서도 잘림 없이 표시되도록 보완했습니다.
- 콤보박스(`FlatCombo`)의 키보드 포커스 테두리를 2px(`#ff8791`)로 통일해 접근성을 높였습니다.

## 1.3.4 — 2026-10-30

- Windows 빌드 Python을 3.12.16(OpenSSL 3.5.9·Expat 2.9.0)으로 갱신하고, 준비·빌드에서 보안 수정 전 인터프리터 사용을 차단합니다.
- PATH의 다른 도구에서 같은 이름의 OpenSSL DLL이 섞이지 않도록 빌드 Python의 원본을 명시하고, 패키징 시 출처·실제 번들 해시를 대조합니다.
- 작은 창에서 갤러리 오류 문구가 필터·정렬·새로고침과 목록을 창 밖으로 밀어내던 문제를 수정했습니다. 목록을 읽지 못한 상태를 빈 갤러리로 안내하지 않습니다.
- 버튼·스위치·접기 버튼의 키보드 포커스를 표시하고, Ctrl+F로 기존 검색어를 바로 바꿀 수 있게 했습니다.
- 작은 설정·연결창에서 Tab으로 이동한 항목이 화면 밖에 숨지 않도록 폼을 자동 스크롤합니다.
- 백신·동기화 프로그램의 짧은 파일 잠금이 풀리면 갤러리 썸네일을 자동으로 다시 읽습니다. 파일 교체 검사를 유지하며 종료·목록 변경·화면 밖 이동 시 대기를 취소합니다.
- GIF 변환 중 반복 오류의 진단 파일 증가를 감시해 변환을 중단하고 원본 MP4를 보존합니다.
- 썸네일 캐시를 정리할 때 전체 기록 대신 삭제할 오래된 항목만 메모리에 보관합니다.
- 세션·환경 비밀값 파일의 Git 제외 규칙을 보강하고 배포 소스에도 .gitignore를 동봉합니다.

## 1.3.3 — 2026-10-28

- 버튼·스위치·콤보박스와 아코디언 버튼에 마우스 호버 커서(손가락)와 필드 호버 테두리를 적용했습니다.
- 미리보기 줌 컨트롤의 버튼 치수(36×36)와 수직 정렬을 맞추고, 배율 라벨 폭을 고정해 레이아웃 떨림을 해소했습니다.
- 미리보기에서 키보드로 확대·축소(+/-), 화면 맞춤(0), 원본 100%(1)를 조작할 수 있는 단축키를 추가했습니다.
- 휴지통 이동 확인창과 예약 확인 대화상자에 통일된 16px 라운딩 다크 카드와 타이틀 헤더를 적용했습니다.
- 갤러리 검색창과 상세 필터(작성자·시작일·종료일)에서 Enter 키를 눌러 바로 검색·적용할 수 있도록 개선했습니다.
- 갤러리 타일 마우스 호버 시 시각적 밝기 반응을 추가하고, 미선택 저장 위치 안내와 예약 관리 섹션 이동을 보완했습니다.
- 관리 목록 항목 호버 반응과 체크박스 커서를 개선하고, 비활성화 콤보박스 화살표 색상을 정돈했습니다.

## 1.3.2 — 2026-10-28

- 저장 시작이 비활성화된 이유를 안내하고 긴 저장 경로에 전체 경로 도움말을 제공합니다.
- 사라진 파일의 선택 수와 전체 선택 해제를 추가하고 예약 시각 오류를 입력 중에 안내합니다.
- 오디오가 있는 영상 미리보기에서 소리를 켜고 끌 수 있으며, 새 파일을 열거나 닫으면 다시 음소거합니다.
- 설정 오류를 설정 창 안에 표시하고 빈 크기 제한 입력을 복원합니다. 브라우저가 없을 때 설치 안내를 표시합니다.
- 좁은 미리보기에서 파일 조작 버튼이 줄바꿈되도록 배치했습니다.
- 실행 기록이 처음 생성되는 동안 목록 조회가 겹쳐도 오류가 나타나지 않도록 처리했습니다.

## 1.3.1 — 2026-10-28

- 선택한 사라진 파일을 다시 받을 때 기존 저장 기록을 임시 삭제하지 않아, 중단이나 초기화 실패에도 기록이 유지됩니다.
- 예약 상태를 읽을 수 없거나 결과가 불완전할 때 예약이 없는 것으로 간주하지 않습니다.
- 계정을 선택하지 않은 경우 전체 계정 보기를 켜야 전체 실행 기록을 표시합니다.
- 동영상 미리보기 도구의 사용하지 않는 오류 출력을 보관하지 않아 손상된 파일 처리 중 메모리 증가를 막습니다.

## 1.3.0 — 2026-10-28

- 항상 찾을 수 있는 관리 화면에 매일 자동 저장 예약 생성·시간 변경·해제, 사라진 파일 관리, 삭제 이력, 작성자·월별 통계와 저장·예약 실행 기록을 추가했습니다.
- 갤러리에 작성자·게시일/저장일 필터와 복수 선택·Windows 휴지통 이동을 연결했습니다. 선택 후 파일 변경과 계정·폴더 변경을 다시 확인합니다.
- 누락 파일을 선택해 다시 받거나 ‘다시 받지 않기’를 설정·해제합니다. 드라이브·권한·클라우드로 확인할 수 없는 항목은 별도로 표시합니다.
- 중단 요청 뒤 정상 종료와 강제 종료를 구분하고, 별도 저장 worker와 미디어 도구·부분 파일·완료 기록의 정리를 보완했습니다.
- CSV 내보내기, 파일 쿠키 로그인과 저장 개수 제한 코드를 제거했습니다. 브라우저 연결·수동 토큰과 이전 사용자 데이터는 유지합니다.
- 공개 GitHub 저장소의 현재 주소를 안내에 반영했습니다.

## 1.2.5 — 2026-10-27

- 브라우저 연결 서버가 헤더·본문을 조금씩 보내는 요청에 계속 묶이지 않도록 요청 전체 읽기 시간을 제한했습니다. 취소·만료 뒤에도 연결 처리가 남는 상황을 막습니다.
- 이미지 미리보기와 원본 크기 확인은 압축된 파일도 64MiB로 제한합니다. 파일 크기 확인 뒤 입력이 커져도 WebP 등을 통째로 읽기 전에 차단하며 원본 파일은 보존합니다.
- 기록 사본을 병합할 때 최신 게시물 본문·해시태그가 버려지던 문제를 수정했습니다. 오래된 사본이나 반복 병합으로 최신 정보가 되돌아가지 않습니다.
- 직접 배포 ZIP을 만들 때도 Qt 창·갤러리·미리보기·대화상자·종료·임시 데이터 정리와 QML 오류 검사를 모두 통과한 보고서를 요구합니다. 실행 검사와 패키징이 같은 검증 함수를 사용합니다.
- 중복된 Windows 작업 인수 문서를 현재 개발·검증 안내 링크 중심으로 정리했습니다. 기존 데이터 호환 코드와 Git 기록·과거 릴리스는 유지합니다.

## 1.2.4 — 2026-10-27

- cookies.txt는 1MB를 넘으면 내용을 해석하기 전에 거절합니다. 검증과 저장 작업이 같은 상한으로 읽어, 아주 큰 파일을 통째로 메모리에 올리지 않습니다.
- 저장 폴더를 다시 읽을 때 파일마다 기록 DB를 조회하지 않고, 이미 읽어 둔 목록에서 찾습니다. 빈 원문 링크가 많은 기록은 한 번에 잠그지 않고 500건씩 채웁니다.
- 손상된 기록의 페이지 복구는 파일 전체를 메모리에 복사하지 않습니다. 이전 백업을 읽지 못하면 복구를 성공으로만 끝내지 않고 그 사실을 알립니다.
- 미리보기 확인 목록은 최근 8,192개만 메모리에 둡니다. 그보다 오래된 항목은 캐시 파일에서 다시 확인하며, 저장된 미리보기는 지우지 않습니다.
- 화면에서 쓰지 않던 연결 주소·선택 경로·확장 설치 슬롯을 제거했습니다.

## 1.2.3 — 2026-10-27

- 데이터베이스 복구(`recovery.salvage`) 시 각 테이블마다 중복 실행되던 `PRAGMA table_info` 쿼리를 1회로 통합하여 복구 및 스키마 검사 성능을 개선했습니다.
- `HistoryStore`의 연결 닫기(`close()`)를 멱등하게 보완하고 컨텍스트 매니저(`__enter__`, `__exit__`)를 지원하여 다중 종료 및 리소스 정리를 안정화했습니다.
- 미리보기 회전 썸네일 생성 시 원본 이미지 객체가 조기 해제되지 않도록 안전성을 강화하고, 썸네일 캐시 조회 시 중복 바이트 복사를 방지해 메모리 할당을 줄였습니다.
- `MainWindow.qml`의 헤더 버튼 및 버전 라벨 프로퍼티 바인딩을 명시적 범위로 한정하여 QML 바인딩 성능을 최적화하고 qmllint 경고를 해소했습니다.
- 작업 디렉터리 내 일회성 벤치마크 파일과 로컬 과거 빌드 잔여 파일들을 정리했습니다.

## 1.2.2 — 2026-10-26

- 저장 중 **자세히 보기**의 미리보기가 잠깐의 파일 공유 잠금 때문에 실패 상태로 남던 문제를 수정했습니다. 명확한 일시 잠금만 짧게 재시도하고 최초 파일 서명을 유지해, 도중에 교체된 파일은 표시하지 않습니다.
- 잠금이 오래가거나 미리보기가 실패하면 **미리보기 다시 불러오기**로 다시 확인할 수 있습니다. 작성자·본문·게시 시각은 유지하며, 중복 클릭·이전 작업 결과·숨긴 상세 카드의 디코딩을 차단합니다.
- 파일 안에 작성자·출처를 기록할 때 초기 읽기·복사 단계의 일시 잠금도 단계당 최대 1초 재시도합니다. 기존 20초 전체 상한, 원본·기존 태그 보존과 중단 순서는 유지합니다.
- 저장 상세는 같은 상위 폴더의 임시 업로드 링크를 구분하고 다른 위치의 일반 하드링크는 거부합니다. Pillow의 초기 읽기 실패 때 입력 스트림이 남는 경계도 보완했습니다.
- 잘못된 선택형 설정으로 앱이 열리지 않던 문제와 저장 완료 알림 뒤 작업 프로세스가 멈췄을 때 앱 종료도 막히던 문제를 수정했습니다.
- 계정 목록·활성 계정·연결 여부를 하나의 암호화 스냅샷으로 읽어 상태 불일치를 막고, 갱신당 읽기·해독을 세 번에서 한 번으로 줄였습니다.
- 느린 썸네일 디코딩을 QML 요청과 공유해 중복 작업을 막고, 디코딩 뒤 파일 경로·링크·클라우드 상태를 다시 확인합니다.
- 메타데이터 목록 보존 검증의 반복 탐색을 제거하고 기록 사본 병합을 순차 처리해 큰 입력의 시간·메모리 비용을 줄였습니다.
- 현재 기록 DB의 헤더가 완전히 손상되어도 검증된 해당 폴더의 백업으로 복구할 수 있습니다. 원본과 백업을 보존하며 잠금·접근 오류에서는 복원을 진행하지 않습니다.
- 예약 저장 로그를 만들지 못하면 저장을 시작하지 않고 실패 안내와 종료코드를 반환합니다.

## 1.2.1 — 2026-10-25

- 갤러리의 필터·정렬·새로고침·미리보기 버튼이 위쪽 줄과 같은 오른쪽 끝에 맞춰집니다. 숨은 로딩 표시가 차지하던 빈 공간을 제거하고 항목 수 옆에서 로딩을 표시합니다.
- 미리보기의 좌우 방향키가 실제 키 입력에서도 동작하도록 수정했습니다. 도구 버튼에 포커스가 있어도 이전·다음으로 이동하며, 본문을 선택할 때는 텍스트 커서 조작을 유지합니다.
- 기존 로그인 파일을 읽거나 해독하지 못했을 때 빈 계정 목록으로 취급해 새 연결 정보로 덮어쓰던 문제를 고쳤습니다. 파일이 없을 때만 새로 만들고, 오류가 있으면 원본을 보존합니다.
- 저장 작업을 강제로 중단하거나 작업 프로세스가 종료될 때 영상 변환 도구가 남아 파일을 계속 쓰지 않도록 Windows 프로세스 정리를 적용했습니다. 기존 메타데이터 도구의 메모리 제한은 유지합니다.
- 빌드 전 소스·QML·배포 입력과 의존성을 기록하고 빌드 후 EXE·전체 실행 폴더 해시를 결합합니다. 같은 버전의 이전 EXE와 바뀐 소스를 묶거나, 검사 뒤 QML·DLL을 바꾼 배포를 차단합니다. 배포 입력의 링크·junction·hardlink 검사도 보완했습니다.
- 생성 spec을 `build/spec`에 모으고 날짜·버전별 검토 및 옛 UI 계획 5개를 현재 개발·보안·성능·검증 안내로 통합했습니다. 과거 원문과 배포 기록은 Git 태그에 유지합니다.

## 1.2.0 — 2026-10-25

- 갤러리 미리보기와 저장 전 확인창의 고정 크기 상한을 없애 앱 창을 넓게 사용합니다. 작은 창에서는 바깥 여백을 유지하고, 사진은 비율을 유지해 표시합니다.
- 두 미리보기의 **창 최대화 / 창 복원**으로 앱 전체 크기를 바꿀 수 있습니다. 앱 창 크기에 따라 미리보기도 함께 커지고 작아집니다.
- 갤러리 게시물 본문을 기본으로 접어 사진 영역을 넓혔습니다. **본문 보기 / 본문 접기**로 확인할 수 있으며 작성자·파일 정보·파일 열기·폴더·원문 보기와 저장 승인·미디어 해제 동작은 유지합니다.
- 미리보기의 **확대·축소·화면 맞춤·드래그 이동**과 사진의 **원본 100%**를 추가했습니다. 마우스 휠로도 확대할 수 있고, 새 파일을 열면 화면 맞춤으로 돌아옵니다. 원본 배율은 안전하게 크기를 확인한 1,600만 화소 이하 사진에서 지원합니다.
- 미리보기에서 **이전 / 다음** 버튼과 좌우 방향키로 현재 검색·정렬 순서대로 이동합니다. 다음 페이지는 백그라운드에서 읽고, 검색이나 선택이 바뀌면 오래된 결과를 버립니다.
- 저장 화면의 **자세히 보기**를 켜면 최근 저장한 파일의 미리보기·작성자·표시 이름·본문·게시 시각·원문을 보여 줍니다. GIF·영상은 첫 장면만 정지 사진으로 표시합니다. 숨겨 둔 동안에는 미리보기를 만들지 않으며 선택은 다음 실행에도 유지합니다.
- 계정 변경 시 계정 설정을 두 번 쓰면서 화면 계정과 실제 암호화 로그인 계정이 달라질 수 있던 문제를 수정했습니다. 한 번에 저장하며, 실패해도 실제 연결 계정을 정확히 표시합니다. 저장 작업은 계정·폴더 설정이 성공한 뒤에만 시작합니다.
- 작은 사진을 불필요하게 큰 크기로 디코딩하던 처리를 줄이고, 원본 보기의 회전·파일 교체·출력 크기 제한을 보완했습니다. 브라우저 연결 실패 안내도 실제 선택한 브라우저를 기준으로 표시합니다.

## 1.1.10 — 2026-10-25

- 계정을 바꿀 때 설정 저장이 실패하면 화면의 계정과 저장 폴더를 마지막 성공 값으로 되돌립니다. 이전에는 화면만 새 계정으로 남고 저장된 설정은 이전 계정이었습니다.

## 1.1.9 — 2026-10-25

- 저장 폴더 선택이 Windows 폴더 창을 사용합니다. 이전 Qt 폴더 창은 처음 연 드라이브 안에만 머물러, 저장 위치가 D 드라이브면 C 드라이브를 고를 수 없었습니다.

## 1.1.8 — 2026-10-25

- X 연결에서 사용할 Chrome·Edge·Firefox를 선택하고 기억합니다. 확장 설치 안내·X 열기·실제 연결이 같은 브라우저를 사용하며, 여러 프로필은 열린 일반 창에서 확인하도록 안내합니다.
- 확장이 보낸 암호화된 응답으로 확장 준비·X 로그인 필요·계정 확인·승인 대기를 표시하고 남은 시간을 보여 줍니다. 8초 동안 응답이 없으면 설치·업데이트·프로필 도움말을 표시하며, 확장 미설치라고 단정하지 않습니다.
- 처음 설치 도움말은 접고, 기존 연결은 바로 재연결할 수 있습니다. 작동하지 않는 자동 확장 불러오기 버튼을 제거했으며 Firefox는 전용 확장 폴더를 준비합니다.
- 확장에서 연결 코드를 확인하면 X 계정을 자동으로 확인합니다. 계정 재확인과 브라우저·앱의 명시적 승인, 취소·만료·기존 연결 보존은 유지합니다. 확장 버전은 1.1.0이며 이전 확장도 세션 전달을 계속 지원합니다.
- 연결 정보 보관·브라우저 계정 확인·실제 X 목록 접근 확인·재연결 필요 상태를 구분합니다. 수동 토큰 보관만으로 로그인 완료처럼 창을 닫지 않으며, 요청 제한·통신 오류·일반 접근 거부를 로그인 만료로 처리하지 않습니다.
- 업데이트한 연결 단계 표시를 사용하려면 브라우저 확장 관리에서 LuvBox 확장을 한 번 새로고침하세요. 앱 계정·설정·저장 기록은 그대로 유지됩니다. 정식 확장 스토어 등록과 확장 없는 로그인 창은 이번 안정판 기능에 포함하지 않습니다.

## 1.1.7 — 2026-10-25

- Chrome에서 확장을 불러올 때 폴더 창이 ‘문서’에서 열리고 그 폴더를 고르면 매니페스트 오류가 나던 흐름을 안내에서 막습니다. 연결창에 선택해야 하는 폴더 경로를 보여 주고, 그 경로를 폴더 창 주소창에 붙여 넣도록 했습니다. `manifest.json`이 있는 폴더만 선택하면 됩니다.
- 앱을 실행할 때 확장 ZIP을 풀어서 설치하지는 않습니다. 연결창을 열면 확장 파일을 `%LOCALAPPDATA%\LuvBox\browser-extension\chromium`에 복사합니다. Chrome 정식 버전은 이 폴더를 자동으로 불러오지 않습니다.

## 1.1.6 — 2026-10-25

- **저장 전 사진 확인**을 켜면 확인창이 뜨지 않고 ‘저장할 사진을 확인해 주세요’에서 멈출 수 있던 문제를 고쳤습니다. 임시 파일의 NTFS 파일 ID가 Qt 신호의 64비트 범위를 넘으면 요청이 화면에 전달되지 않았습니다.
- 연결 설치 안내의 ‘브라우저에 확장 불러오기’가 Chrome에서 실제로 불러오지 못하는데도 성공처럼 안내하던 문제와, ‘확장 관리 열기’가 관리 화면 대신 새 탭만 열던 문제를 고쳤습니다. Chrome은 수동 설치 단계로 안내하고, 관리 화면 주소는 복사해 둡니다.
- 브라우저 확장 파일을 `%LOCALAPPDATA%\LuvBox\browser-extension`에 복사해 안내합니다. 이전 버전 폴더를 지워도 설치한 확장이 깨지지 않습니다. 1.1.5 이하 폴더에서 불러온 확장은 한 번 다시 불러와 주세요.
- 창이 작거나 화면 배율이 커서 저장 화면·설정·연결창 내용이 잘릴 때 스크롤바를 항상 표시합니다. 이전에는 마우스를 올리기 전까지 보이지 않아 ‘저장 시작’과 일부 설정이 가려진 것처럼 보였습니다.
- ‘다시 받지 않기’로 숨긴 사라진 파일은 갤러리에 ‘파일 없음’으로 다시 나오지 않습니다. 갤러리 설명은 파일명 대신 게시일을 보여 주고, 미리보기에 파일명과 게시 시각을 표시합니다.
- README와 사용 안내에 설치·업데이트 방법을 추가했습니다.

## 1.1.5 — 2026-10-24

- 저장 기록 DB가 손상돼 저장이 멈추면 저장 화면에 **기록 복구**를 표시합니다. 확인 후 손상된 파일을 먼저 백업하고, 읽을 수 있는 기록과 최근 백업으로 DB를 다시 만듭니다. 사진·영상과 중복 방지 기록은 바꾸지 않으며, 같은 계정·폴더의 저장이 실행 중이면 복구하지 않습니다. 1.1.3에서 이전 화면을 정리하며 빠졌던 복구 경로입니다.
- 갤러리 목록을 읽을 때 파일마다 상위 폴더 전체의 링크 검사를 반복하지 않고 폴더별로 한 번만 확인합니다. 썸네일마다 기록 DB를 다시 열던 처리도 없앴습니다. 합성 사진 2,000개 기준 200개 페이지 읽기는 약 198→33ms, 썸네일당 처리 시간은 약 8.9→2.4ms입니다. 링크·폴더 연결로 바뀐 파일은 디코딩 전후에 계속 거부합니다.
- 화면에서 쓰지 않던 별도 Chrome/Edge 새 로그인 코드(임시 프로필·DevTools 파이프·쿠키 읽기)와 계정 기록 합치기·MP4 일괄 GIF 기록 교체·작성자 샘플·휴지통 자리표시 같은 이전 화면 전용 코드를 제거했습니다. 기존 기록·합친 기록의 데이터 호환은 유지합니다.
- 이전 Tk 화면 기준의 검수·검증 문서를 저장소에서 정리하고 안내 문서를 현재 연결 방식에 맞췄습니다.

## 1.1.4 — 2026-10-24

- 로그인·설정·요청 제한·이어받기 표시·예약 결과·기록 내보내기·복구 파일을 바꿀 때, Windows가 대상을 잠깐 잠그면 한 번 실패로 끝내지 않고 짧게 다시 시도합니다. 권한이 계속 없으면 이전 파일은 그대로 둡니다.
- 미리보기는 바로 가기와 폴더 연결을 따라 열지 않습니다. 메타데이터 기록과 같이 링크 대상은 읽지 않습니다.
- 별도 브라우저 로그인에서 내부 확인이 실패하면 영문 진단 대신 고정된 안내를 보여 줍니다.

## 1.1.3 — 2026-10-24

- 이전 Tk 화면·실행 옵션·전용 도구·테마 자산과 Tcl/Tk 배포 의존성을 제거하고 Qt만 사용합니다. 예약 실패 알림과 자체 점검도 Qt로 통일하며 기존 데이터 호환은 유지합니다.
- EXE에서 저장을 시작하자마자 ‘X 목록을 읽지 못했습니다’로 끝나는 오류를 수정했습니다. 빌드용 Python의 SSL 초기화에 필요한 인증서 보조 파일을 함께 동봉합니다.
- ZIP 생성 전에 실제 EXE가 가짜 연결 정보로 X 추출기·HTTPS 초기화·첫 요청 준비까지 진행하는지도 오프라인으로 검사합니다. 실제 계정·네트워크를 사용하지 않으며 초기화 오류를 통과시키지 않습니다.
- 읽지 못하는 기존 설정을 빈 설정으로 덮어쓰지 않습니다. 설정 저장이 실패하면 화면과 저장 확인 옵션을 되돌리고 다운로드를 시작하지 않습니다.
- 여러 앱 창의 계정 연결·설정 변경은 Windows 프로세스 간 잠금으로 순서대로 저장해 서로의 변경을 잃지 않게 합니다.
- 반복해서 좋아요를 채울 때 정렬 키의 실수 정밀도가 소진되는 문제를 수정하고, 대량 초기 기록의 삽입 비용을 줄였습니다.
- 갤러리를 초기화한 뒤 이전 디코딩 작업이 캐시와 준비 상태를 다시 채우는 경합을 막습니다.
- GIF 저장 확인에서는 미리보기 파일을 해제한 뒤 승인하고, 요청이 바뀌면 오래된 승인을 버려 파일 이동 실패와 잘못된 승인을 막습니다.
- 보안 수정 버전인 Pillow 13.0.0·certifi 2026.10.19·setuptools 84.1.0으로 고정 의존성을 갱신했습니다.

## 1.1.2 — 2026-10-24

- QtCore 시작 실패를 수정했습니다. 빌드 환경의 Poppler용 ICU가 Windows 시스템 ICU를 가리는 원인이었으며, 빌드 중 System32를 우선하고 잘못된 ICU 동봉을 차단합니다. 이전 Qt 개발 빌드 대신 이 버전을 사용하세요.
- ZIP 생성 전에 실제 EXE의 Windows 창·갤러리 썸네일·사진 미리보기·설정·연결창·정상 종료를 격리 점검합니다. 실패하거나 EXE가 점검 뒤 바뀌면 패키징하지 않습니다. 실제 계정·사용자 미디어·예약 변경·X 접속은 사용하지 않습니다.
- 예약 확인창의 높이 바인딩 루프도 수정했습니다. 대규모 성능 측정 대신 이번 시작 오류에 필요한 회귀와 실제 실행을 확인합니다.
- 실제 Windows EXE와 ZIP 한글·공백 추출 경로의 실행 점검을 통과했습니다. 갤러리 썸네일·사진 미리보기·설정/연결/예약 확인창·정상 종료를 확인했으며 실제 X 인증이나 예약 변경 테스트는 하지 않았습니다.

## 1.1.1 — 2026-10-24

- 브라우저 연결창에 확장 관리 열기·폴더 경로 복사·X 열기를 연결했습니다. 기존 두 로그인 방식과 최종 승인 절차를 유지하며 확장을 자동 설치하지 않습니다.
- 기존 연결이 있으면 설치 안내를 접어 두고 바로 연결할 수 있게 했습니다. Chrome 제출용 확장 ZIP·아이콘·개인정보처리방침 초안·제출 안내를 준비하되 실제 등록·승인으로 표시하지 않습니다.
- 기존 자동 저장 예약의 상태를 확인하고, 확인창을 거쳐 해제하거나 같은 시간으로 현재 버전에 연결할 수 있습니다. 새 예약 생성과 진행 중인 저장 강제 종료는 하지 않습니다.
- 이전 버전의 활성 예약은 저장 화면에서 안내하고, 예약이 없는 신규 사용자에게 관리 기능을 계속 노출하지 않습니다. 조회·연결 준비는 UI 밖에서 처리합니다.
- 추가 테스트·성능 측정·앱 실행은 하지 않았으며 공개 업로드·푸시는 사용자 확인 후에만 합니다.

## 1.1.0 — 2026-10-24

- 버전은 숫자로 된 주.부.수정 형식만 사용합니다. 기존 접미사 개발 빌드는 보존합니다.
- Windows EXE의 파일·제품 버전 정보도 같은 앱 버전으로 기록합니다.
- 계정 연결 중 상태와 계정 변경 실패를 저장 화면에서도 표시합니다.
- 연결 작업이 완전히 끝난 뒤 버튼을 다시 활성화하고, 시작하지 못한 토큰 입력은 지우지 않습니다. 연결 취소·승인·현재 계정 해제의 상태와 안내를 정리했습니다.
- 추가 테스트·성능 측정·앱 실행은 하지 않습니다. 숫자 버전 전환이 안정성 확인이나 공개 배포 승인을 뜻하지 않습니다.

## 1.1.0a2 — 개발용 알파 · 2026-10-24

- 진한 블랙·레드 테마 하나로 통일하고 테마 선택 메뉴를 없앴습니다. 앱 아이콘과 버튼·선택·팝업의 색상을 맞췄습니다.
- 아이디 입력 후 바로 저장을 시작할 수 있게 하고, 미리보기 로딩·오류와 일부 메타데이터 기록 실패를 안내합니다.
- 기존 파일 일괄 이름 변경은 앱 기능으로 추가하지 않습니다. 저장·갤러리와 고급 하나, 두 로그인 방식에 집중합니다.
- 추가 테스트·성능 측정·앱 실행은 하지 않았습니다. 개발용 빌드와 공개 배포 승인은 별개입니다.
- 실제 Qt 앱의 폴더형 EXE와 소스·사용 안내를 동봉한 ZIP을 로컬 생성했습니다. 기존 1.0.0 산출물은 보존합니다.
- 불필요한 Qt PDF·가상 키보드·QML 디버거·Mesa 소프트웨어 OpenGL을 제외하고 재유입 시 패키징을 중단합니다. Qt/PySide·재생용 FFmpeg의 버전별 원본 소스·빌드 자료와 원본 라이선스 고지를 ZIP에 동봉합니다.

## 1.1.0a1 — 개발용 알파 · 2026-10-24

사진을 쉽게 저장하고 보는 앱으로 전환하는 개발 버전입니다. 안정 배포 완료판이 아닙니다.

- 앱 아이콘에 맞춘 진한 블랙·레드 단일 테마를 사용합니다. 밝음·어두움·시스템 테마 선택을 없애고 저장·갤러리·연결·설정·확인창의 색상을 통일합니다.
- 기본 진입점을 Qt Quick 저장 화면으로 바꾸고 실제 저장 프로세스·계정 연결·기존 사진 기록 조회를 연결했습니다. 기존 다운로드 엔진·로컬 기록·DPAPI 저장 형식은 재사용합니다.
- 오른쪽 스크롤바는 내용이 넘칠 때 계속 표시합니다. 별도 Chrome 새 로그인과 CSV·통계·레거시 관리 메뉴는 기본 UI에서 제외했습니다.
- 사진·GIF·MP4 미리보기와 저장 확인, 일반 설정·고급 하나를 연결했습니다. Qt 휴지통/복구·예약 관리 화면은 아직 없으며 가짜 버튼으로 표시하지 않습니다.
- 갤러리는 연속 스크롤, 작게/보통/크게, 선택 후 동작, 마우스 휠 가속을 사용합니다. 부가 관리 기능은 고급으로 모읍니다.
- 새 다운로드 파일명 앞에 작성자 X 아이디를 붙입니다. 기존 파일은 자동으로 이름을 바꾸지 않습니다.
- 일부 파일의 작성자·출처 기록에 실패하면 저장 화면에 안내합니다. 받은 파일은 유지합니다.
- 미리보기의 로딩·열기 실패를 표시하고, 토큰 방식에서 아이디 입력 후 바로 저장을 시작할 수 있게 합니다. 갤러리의 파일 열기는 지원 미디어 확장자로 제한합니다.
- 파일 메타데이터의 작성자·본문·출처·계정 식별자를 구분합니다. 타인의 설명을 임의로 덮어쓰지 않습니다.
- PySide6/Qt 6.10.3을 기본 의존성으로 고정하고 QML·라이선스·선택적 PyInstaller QML hook을 빌드/소스 ZIP 구성에 추가합니다.
- 기존 Tk 구현과 자체 점검 경로를 보존합니다. 기존 1.0.0 배포본은 이 버전 산출물로 취급하지 않습니다.

### 알파 제한

- 사용자 요청에 따라 실제 프로젝트 반영을 우선하며, 이번 제품 UI 연결 뒤 추가 테스트·검사·성능 측정·수동 확인·의존성 설치·빌드·ZIP 생성은 실행하지 않았습니다. 이전 갤러리 시제품 결과를 현재 제품 UI나 배포본의 성공으로 확대하지 않습니다.
- Qt 전용 PyInstaller hook과 DLL/QML/미디어 플러그인 포함 설정은 준비한 코드이며, 새 EXE·ZIP의 실행·배포 성공은 미확인입니다. 새 설치 환경과 한글·공백 경로도 이번 알파에서 재확인하지 않았습니다.
- Qt Multimedia의 재생용 FFmpeg 라이브러리는 앱의 별도 GIF 변환용 FFmpeg 7.1 실행 파일과 다릅니다. 실제 배포에 포함되는 Qt/미디어 구성요소의 대응 소스·저작권 고지와 재배포 조건을 충족한 뒤 공개 배포해야 합니다. 원문 라이선스 동봉만으로 해당 절차가 완료됐다고 주장하지 않습니다.
- 브라우저 로그인, 실제 저장/취소, 저장 확인창, 기존 기록 연속성, 종료 정리의 제품 통합은 개발 중입니다. 연결 방법의 성공을 모든 계정/환경에 보장하지 않습니다.
- `main` 푸시와 GitHub 릴리스 업로드는 사용자 확인 없이 진행하지 않습니다.
