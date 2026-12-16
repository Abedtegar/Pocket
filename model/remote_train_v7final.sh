#!/usr/bin/env bash
# Run FINAL v7 (cara A: dengan data sekunder, semua sesi dilatih, tanpa test) di server GPU Linux.
# Butuh di folder yang sama: v7_upload.zip (dari prepare --test-sess "") dan remote_train_v7.sh.
#   export ROBOFLOW_API_KEY=...        # Private API Key, untuk mengunduh dataset sekunder
#   bash remote_train_v7final.sh 2>&1 | tee train_v7final.log
# Hasil: /guardian/hasil_v7final.tgz  (hasil_v7final/sec1/yolov5n_gunting_pisau_v7_sec1.onnx + train/)
set -euo pipefail
cd "$(dirname "$(realpath "$0")")"
[ -n "${ROBOFLOW_API_KEY:-}" ] || { echo "ROBOFLOW_API_KEY belum di-export"; exit 1; }
[ -f v7_upload.zip ] || { echo "v7_upload.zip tidak ada di $(pwd)"; exit 1; }
PY=$(command -v python3 || command -v python)
"$PY" - <<'EOF'
import zipfile
n = zipfile.ZipFile('v7_upload.zip').namelist()
t = sum('/test/' in x for x in n)
assert t == 0, f'zip masih berisi {t} file test: ini zip A/B, bukan zip final'
print('zip final OK:', sum('/train/images/' in x for x in n), 'gambar train,',
      sum('/val/images/' in x for x in n), 'gambar val')
EOF
SEC_FRACS=1 RES=hasil_v7final exec bash remote_train_v7.sh v7_upload.zip
