[English](README.md) | **한국어**

# NVIDIA VBIOS Studio v0.5

**GTX 10 시리즈(Pascal)부터 향후 RTX 60 시리즈+까지** 지원하는 **다세대 NVIDIA VBIOS 추출기 · 범용 읽기 전용 ROM 검사기 · GB20x 플래시리스 VBIOS 편집기 · 안전 레지스트리 로더 · 재부팅 검증 데스크톱 도구**입니다.

> **주의:** 수정되거나 미서명된 VBIOS ROM은 오직 **플래시리스 레지스트리 오버라이드**(`vbios` `REG_BINARY`) 방식으로만 적용할 수 있습니다. `nvflash64`를 통한 직접 SPI 플래싱은 **온전한 공식 서명 NVIDIA ROM**에 한해 서명 우회 옵션 없이(`-6`/`-5`/`-4`/`--protectoff`/`--overridesub`/`--overrideid` 미사용) 공식 `--auto` 모드와 **필수 사전 SPI 백업(`--save`)**이 완료된 경우에만 허용됩니다.

---

## 언어 전환 (English 기본 / 한국어 선택)

- 기본 인터페이스는 **English**입니다.
- **GUI 실시간 전환:** 앱 상단 헤더 우측의 언어 선택 드롭다운(`English` / `한국어`)으로 재시작 없이 즉시 전환할 수 있으며, 선택값은 `state/settings.json`에 저장됩니다(`--dry-run` 모드에서는 저장하지 않음).
- **CLI / 실행 옵션:**
  ```powershell
  python run_vbios_studio.py --lang ko
  python run_vbios_studio.py --cli-status --lang ko
  ```

---

## GPU 세대별 호환성 매트릭스

| 세대 / 시리즈 | 계열 ID | ROM 추출 (`NvAPI` / `nvflash64 --save`) | ROM 검사 (PCIR/NPDS/BIT) | 자체 편집 | 플래시리스 레지스트리 로드 |
| --- | --- | :---: | :---: | :---: | :---: |
| GTX 900 (Maxwell) | `GM20x` | 지원 | 지원 | 읽기 전용 검사기 | 미지원 (Turing 이상 필요) |
| GTX 10 시리즈 (Pascal) | `GP10x` | 지원 | 지원 | 읽기 전용 검사기 | 미지원 (Turing 이상 필요) |
| Volta | `GV10x` | 지원 | 지원 | 읽기 전용 검사기 | 미지원 (Turing 이상 필요) |
| GTX 16 / RTX 20 (Turing) | `TU10x` | 지원 | 지원 | 읽기 전용 검사기 | 검증된 지원 (512 KiB GSP 한도) |
| RTX 30 (Ampere) | `GA10x` | 지원 | 지원 | 읽기 전용 검사기 | 검증된 지원 (512 KiB GSP 한도) |
| Ampere 데이터센터 | `GA100` | 지원 | 지원 | 읽기 전용 검사기 | 차단 (데이터센터) |
| RTX 40 (Ada Lovelace) | `AD10x` | 지원 | 지원 | 읽기 전용 검사기 | 검증된 지원 (512 KiB GSP 한도) |
| Hopper / Blackwell 데이터센터 | `GH100` / `GB100` | 지원 | 지원 | 읽기 전용 검사기 | 차단 (데이터센터) |
| RTX 50 (Blackwell) | `GB20x` | 지원 | 지원 | 지원 (`v3` 오브젝트 디렉터리) | 검증된 지원 |
| 향후 RTX 60 시리즈+ | `FUTURE_NV` | 지원 | 지원 | 읽기 전용 검사기 | 실험적 (명시적 옵트인 필요) |

---

## ROM 추출 방식 (읽기 전용)

| 방식 | 준비 사항 | 결과 및 완전성 |
| --- | --- | --- |
| **내장 `NvAPI` (`NvAPI_GPU_GetVbiosImage`)** | 외부 도구 불필요 | 실행 중인 GPU 메모리의 VBIOS 섀도 카피를 SHA-256 및 메타데이터 사이드카와 함께 저장합니다. 일부 드라이버는 부분/절단된 섀도 카피를 반환할 수 있으며 백업 보관함에 **`NvAPI (부분)`**으로 표시됩니다. |
| **읽기 전용 `nvflash64 --save`** | 사용자가 직접 준비한 `nvflash64.exe` / `nvflash.exe` (선택) | 보관·검사·GB20x 편집에 적합한 **전체 SPI ROM** 덤프(`SPI 전체`)를 저장합니다. 오직 읽기 전용으로만 실행되며 플래시 쓰기는 절대 수행하지 않습니다. 대시보드 탭(`찾아보기...`) 또는 `--nvflash-path`로 경로를 지정할 수 있습니다. |

---

## 왜 플래시리스(Registry Override) 방식을 사용하나요?

- 최신 RTX 50 시리즈(GB20x) 노트북/데스크톱에서 `nvflash64` 플래싱은 암호화 서명 검증 단계(약 97%)에서 차단되거나 브릭 위험이 있습니다.
- Windows 드라이버 `616.56+` / `621.x`는 활성 디스플레이 어댑터 레지스트리 키(`HKLM\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-...}\XXXX`)의 `vbios` 바이너리 값을 로드해 메모리상에서 오버라이드를 적용할 수 있습니다.
- **`EnableGpuFirmware = 0x11`을 절대 사용하지 않습니다.** 616.56+ / 621.x 드라이버에서 `EnableGpuFirmware=0x11`을 강제 설정하면 GSP 펌웨어 모드로 인해 디스플레이 드라이버 리셋이 발생할 수 있습니다. 본 도구는 기존 `EnableGpuFirmware` 값을 수정하지 않고 그대로 보존합니다.

---

## 빠른 시작

### 1. 상태 점검 및 ROM 추출 (읽기 전용 CLI)
```powershell
python run_vbios_studio.py --cli-status --lang ko
python run_vbios_studio.py --gpu 0 --extract-rom backups\gpu0.rom
python run_vbios_studio.py --gpu 0 --extract-rom backups\gpu0_spi.rom --extract-method nvflash --nvflash-path C:\Tools\nvflash64.exe
```
새 CLI 옵션:
- `--gpu <index>`: 상태 확인 및 추출 대상 GPU 인덱스 (기본값: `0`).
- `--extract-rom <path>`: 대상 GPU의 VBIOS ROM을 읽기 전용으로 `<path>`에 추출하고 종료.
- `--extract-method <auto|nvapi|nvflash>`: 추출 전략 선택 (기본값: `auto`).
- `--nvflash-path <path>`: 읽기 전용 `--save` 추출에 사용할 `nvflash64.exe` / `nvflash.exe` 경로(선택).

GUI 없이 현재 활성 GPU, 드라이버 호환성, **활성/비활성 레지스트리 키**, Windows 빠른 시작 상태, NvAPI 메모리 VBIOS 읽기 상태를 안전하게 확인합니다.

### 2. GUI 실행
- 단일 실행 파일: `NVIDIA_VBIOS_Studio.exe`
- 터미널(소스 실행):
```powershell
python run_vbios_studio.py
python run_vbios_studio.py --lang ko
```
- 시뮬레이션(실제 HKLM/RunOnce/재부팅 미실행):
```powershell
python run_vbios_studio.py --dry-run
```
- 재부팅 후 검증 팝업 자동 실행:
```powershell
python run_vbios_studio.py --post-reboot-verify
```

---

## 탭별 사용 가이드

1. **1. 대시보드 & 백업**
   - **멀티 GPU 선택 드롭다운**(`대상 GPU`)과 **GPU 세대 및 기능 호환성 카드**(`ROM 추출`, `ROM 검사`, `자체 편집`, `플래시리스 로드`)를 제공합니다.
   - 활성 GPU(예: `...\0002`)와 비활성/유령 키(예: `...\0000`, 쓰기 금지)를 명확하게 구분해 표시합니다.
   - 드라이버 호환성(`>= 616.56`), `EnableGpuFirmware` 보존 상태, Windows 빠른 시작(`HiberbootEnabled`), 관리자 권한 여부를 확인합니다.
   - **내장 NvAPI**와 선택적 **읽기 전용 `nvflash64 --save`** 두 가지 추출 방식을 지원하며, 백업 보관함에서 `SPI 전체`, `NvAPI`, `NvAPI (부분)` 배지 및 SHA-256·메타데이터를 확인합니다.

2. **2. VBIOS 편집기**
   - **Blackwell (`GB20x` / `gb20x-object-directory-v3`)**: 105개 오브젝트 SHA-384, 디렉터리 SHA-384, PCIR/NPDS 체크섬 무결성을 실시간 검증하고 전력 한도(`power_min_w`, `power_default_w`, `power_max_w`, `notebook_base_tgp_w`)와 열 정책(`max_operating_temp_c`)을 편집합니다. `power_max_w`가 원본 대비 `+20 W`를 초과하면 OEM 안전 경고를 표시합니다.
   - **기타 모든 세대 (GTX 10 Pascal ~ RTX 40 / 향후 RTX 60+)**: 자동으로 **범용 읽기 전용 ROM 검사기 모드**로 전환되어 아키텍처/계열, BIT VBIOS 버전·빌드 날짜, 체인 완전성, 전체 PCIR/NPDS/NPDE 이미지 체인 및 체크섬을 표시합니다. 외부에서 수정된 ROM을 **안전 적용 탭으로 전달**하는 것도 가능합니다.
   - `orig_backup.rom`, `orig_backup-edited.rom`, `orig_backup-edited.rom.json`은 실수로 덮어쓰지 않도록 보호됩니다.

3. **3. 안전 적용 & 복구**
   - **ROM 서명 및 무결성 분석** 카드(`verified_official`, `likely_official_unverified`, `modified_unsigned`, `incomplete_shadow`, `invalid_rom`)와 **`nvflash64`로 서명 확인 (`--version`)** 버튼을 제공합니다.
   - **적용 방식 선택기**에서 두 가지 모드를 전환할 수 있습니다:
     - **플래시리스 레지스트리 오버라이드 (기본값)** — 수정 ROM 및 공식 ROM 모두 안전하게 적용(벽돌 위험 0%).
     - **공식 서명 ROM 직접 SPI 플래싱 (`nvflash64`)** — 서명 우회 없는 공식 `--auto` 모드 전용이며, 수정/미서명/불완전/손상된 ROM에서는 이유와 함께 **자동으로 비활성화**됩니다. 백그라운드 `QThread`로 출력을 실시간 스트리밍하며 4개 안전 확인 체크가 필수입니다.
   - 7단계 사전 안전 검증(관리자 권한, 드라이버 버전, 활성 레지스트리 키, PCI ID/PCIR·NPDE 체인, GB20x 무결성, 실시간 VBIOS 버전 일치 여부, 빠른 시작 상태)을 수행합니다.
   - 차세대 `FUTURE_NV` (RTX 60+) GPU/ROM 감지 시 명시적 **실험적 옵트인 체크박스**를 표시하며, 구형(Turing 미만) GPU는 이유와 함께 안전하게 차단합니다.
   - 적용 전 반드시 **4개 안전 확인 체크박스**를 모두 체크해야 하며, 쓰기 직전 `recovery/emergency_unload_vbios.reg` 및 `.bat` 긴급 복구 파일을 자동 생성합니다.
   - `state/pending_verification.json` 저장 및 `HKCU\...\RunOnce`(단일 `.exe` 실행 시 자동으로 자기 자신 경로 등록) 후 선택적으로 15초 재부팅 카운트다운을 표시합니다.

### 공식 서명 ROM 직접 SPI 플래싱 및 드라이버 무응답 방지 (4중 보호)

온전한 공식 서명 NVIDIA VBIOS를 직접 플래싱할 때 화면 깜빡임 및 드라이버 교착 상태를 방지하기 위해 다음 4중 보호를 적용합니다:
1. **CPU 소프트웨어 Qt 렌더링:** 플래싱 중 디스플레이 드라이버 화면이 꺼지거나 리셋되어도 GUI가 멈추지 않고 응답을 유지합니다.
2. **GPU 핸들 정리(Quiescing):** `nvflash64` 실행 전 실시간 모니터링(`MonitorTab`)을 일시정지·대기하고 모든 `NvAPI` 핸들을 안전하게 해제합니다.
3. **필수 사전 SPI 백업 및 즉시 플러시 로그:** 먼저 전체 SPI 백업(`nvflash64 --save`)을 수행하며 실패 시 쓰기 전에 즉시 중단합니다. 모든 진행 로그를 `state/flash_transaction.log`에 기록합니다.
4. **자동 `pnputil` 복구 및 재부팅 후 진단:** 드라이버가 실시간으로 응답하지 않을 경우 `pnputil /enable-device` 및 `/restart-device`로 복구를 시도하고 `RunOnce` 재부팅 후 진단을 등록합니다.

4. **4. 재부팅 후 진단**
   - 6단계 자동 검증: ① 재부팅 및 빠른 시작 ② 레지스트리 무결성 ③ 드라이버/PnP 상태 ④ NvAPI 실행 VBIOS 바이트 비교 ⑤ `nvidia-smi` 전력 한도 및 **노트북 EC/Dynamic Boost 제한 탐지** ⑥ Windows 이벤트 로그(`nvlddmkm` / `Display` / `nvpcf`).
   - 1-클릭 원본 복구(Unload) 및 진단 리포트 JSON 내보내기를 지원합니다.

5. **5. 실시간 모니터링**
   - `pyqtgraph` 기반 다크 테마 실시간 차트(전력 vs Enforced/Max 한도, 온도, 코어/메모리 클럭 — 최근 120 샘플).
   - 관리자 권한에서 안전한 범위(`[min, max]`) 내 런타임 전력 한도(`nvidia-smi -pl`) 조절 기능을 제공합니다.

---

## ⚠️ Windows 빠른 시작(Fast Startup) 및 긴급 복구 안내

### 반드시 **'다시 시작(Restart)'**을 사용하세요
Windows의 **빠른 시작 켜기(`HiberbootEnabled=1`)**가 활성화되어 있으면 일반 **'시스템 종료 후 전원 켜기'** 시 드라이버와 커널 상태가 최대 절전 상태에서 복원되어 VBIOS 오버라이드 적용/복구가 반영되지 않습니다.

### 안전모드 긴급 복구 방법
부팅 이상이나 장치 관리자 `Code 43` 발생 시:
1. Windows 안전모드로 부팅합니다.
2. `recovery\emergency_unload_vbios.bat` 파일을 마우스 우클릭 → **관리자 권한으로 실행**합니다.
   (또는 `recovery\emergency_unload_vbios.reg` 파일을 병합합니다.)
3. 완료 후 Windows를 **다시 시작(Restart)** 하면 하드웨어 순정 VBIOS로 복귀합니다.

---

## 실제 테스트 환경 참고 (RTX 5070 Laptop GPU)

`python run_vbios_studio.py --cli-status`로 확인한 실제 시스템 구성 예시입니다.

| 항목 | 확인된 값 |
| --- | --- |
| GPU / PCI ID / 계열 | NVIDIA GeForce RTX 5070 Laptop GPU (`10de:2d18`, `GB20x`) |
| Subsystem / Bus | `0x8E35103C` / `00000000:01:00.0` |
| 드라이버 버전 / PnP | `621.47` (`>= 616.56` 지원됨, `PnP=OK`, `Problem=0`) |
| 활성 레지스트리 키 | `HKLM\SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}\0002` |
| 비활성/유령 키 (쓰기 금지) | `...\0000` (자동 감지 및 쓰기 배제) |
| `EnableGpuFirmware` | `absent` (수정하지 않고 보존) |
| 실시간 전력 한도 (`nvidia-smi`) | `Default 80.0W` / `Min 5.0W` / `Max 115.0W` / `Enforced 90.9W` (EC/Dynamic Boost 영향 확인) |
| 실시간 VBIOS / NvAPI 읽기 | `98.06.2a.40.da` (`465,664 B` 읽기 성공) |
| 참조 파일 `orig_backup.rom` | 내장 버전 `98.06.2a.80.75` (105 오브젝트, 체인 `0x35800`..`0x115400`, `916,480 B`) — 실시간 버전 불일치 경고 작동 대상 |
| Windows 빠른 시작 | `HiberbootEnabled=1` (켜짐 — 반드시 **다시 시작** 사용 필요) |

---

## 제한 사항

- **노트북 EC / Dynamic Boost (NVPCF) 제한:** VBIOS 오버라이드가 정상 적용되어도 노트북 제조사의 EC 또는 Dynamic Boost 정책이 실제 `Enforced Power Limit`을 낮게 유지할 수 있습니다.
- **VBIOS 버전 불일치 주의:** 현재 실행 중인 GPU와 다른 서브시스템/버전의 백업본을 적용하면 드라이버 초기화 오류가 발생할 수 있습니다.
- **향후 드라이버 변경 가능성:** 플래시리스 레지스트리 오버라이드는 NVIDIA 드라이버 내부 동작에 의존하므로 향후 드라이버 업데이트에서 동작이 달라질 수 있습니다.
- **GA100 데이터센터 GPU**는 안전상 지원 대상에서 제외됩니다.

---

## 면책 조항 및 참고 프로젝트

- 본 도구의 사용으로 인한 하드웨어 발열, 전원부/어댑터 손상, 시스템 불안정, 데이터 손실에 대한 모든 책임은 사용자에게 있습니다.
- 플래시리스 VBIOS 레지스트리 로더 프로토콜 및 GB20x 오브젝트 디렉터리 구조 참고:
  - `Panchovix/nvidia-windows-vbios-vix-loader`
  - `nvidia-vbios-vix-editor`

## 설치, 단일 `.exe` 빌드 및 라이선스

```powershell
git clone https://github.com/BreakZD/nvidia-vbios-studio.git
cd nvidia-vbios-studio
pip install -r requirements.txt
python run_vbios_studio.py --lang ko
```

### Windows 단일 파일 `.exe` 빌드
```powershell
pip install pyinstaller
python scripts/build_exe.py
```
`dist\NVIDIA_VBIOS_Studio.exe` (단일 창 모드 실행 파일)를 생성하고 파일 크기 및 SHA-256 해시를 출력합니다. 쓰기 폴더(`backups/`, `recovery/`, `state/`)는 `.exe` 옆에 자동 생성됩니다.

이 프로젝트는 **GNU General Public License v3.0** (`GPL-3.0-or-later`) 라이선스를 따릅니다. 자세한 내용은 [LICENSE](LICENSE) 파일을 참고하세요.

