#!/usr/bin/env bash
# Training v7 (gunting + pisau: v5 gunting + sajam v3 bersih S009/S010 + sekunder) di server GPU Linux.
#   export ROBOFLOW_API_KEY=...        # Private API Key, untuk mengunduh dataset sekunder
#   bash remote_train_v7.sh v7_upload.zip 2>&1 | tee train_v7.log
# Menjalankan satu run per nilai SEC_FRACS (default "1 0" = A: dengan sekunder, B: tanpa sekunder), berurutan.
# Hasil: guardian/$RES.tgz berisi $RES/sec1, $RES/sec0, ...
# Opsi env: SEC_FRACS ("1 0"), EPOCHS (150), BATCH (64), WORKERS (min(nproc, 8)), NEG_RATIO (0.5), PISAU_OS (2),
#           RES (hasil_v7). Run final (zip dari prepare --test-sess ""):
#   SEC_FRACS=1 RES=hasil_v7final bash remote_train_v7.sh v7_upload.zip 2>&1 | tee train_v7final.log
set -euo pipefail
for v in /venv/main/bin/activate /opt/conda/bin/activate; do
  if [ -f "$v" ] && ! command -v python >/dev/null; then source "$v"; fi
done
command -v python >/dev/null || { echo "python tidak ditemukan; aktifkan venv dulu"; exit 1; }
ZIP=$(realpath "${1:-v7_upload.zip}")
SEC_FRACS=${SEC_FRACS:-"1 0"}
EPOCHS=${EPOCHS:-150}; BATCH=${BATCH:-64}; NEG_RATIO=${NEG_RATIO:-0.5}; PISAU_OS=${PISAU_OS:-2}; RES=${RES:-hasil_v7}
N=$(nproc); WORKERS=${WORKERS:-$(( N < 8 ? N : 8 ))}

if command -v apt-get >/dev/null && ! ldconfig -p | grep -q libGL.so.1; then
  apt-get update -qq && apt-get install -y -qq libgl1 libglib2.0-0 >/dev/null
fi

W=${W:-/guardian}
mkdir -p "$W"
rm -rf "$W/upload_v7"
python -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" "$ZIP" "$W/upload_v7"
cp "$W"/upload_v7/train_v7.py "$W"/upload_v7/train_v6.py "$W"/upload_v7/train_v5.py "$W/"
cd "$W"
nvidia-smi -L
test -d yolov5 || git clone -q https://github.com/ultralytics/yolov5
# versi dikunci ke yang terbukti jalan (laptop & run v5/v6): ultralytics terbaru mengubah intersect_dicts()
git -C yolov5 fetch -q origin 2>/dev/null || true
git -C yolov5 checkout -q 33ae15ef99bd04ce1d3f12155b8a85f355d73351
python -m pip install -q -r yolov5/requirements.txt albumentations roboflow onnx onnxruntime onnxslim "ultralytics==8.4.220"
python -c "import ultralytics; print('ultralytics', ultralytics.__version__)"
python -c "import torch; assert torch.cuda.is_available(), 'GPU tidak terbaca'; print('torch', torch.__version__, torch.cuda.get_device_name(0))"

rm -rf "$RES" && mkdir "$RES"
for F in $SEC_FRACS; do
  T="sec${F}"
  echo "===================== RUN $T (SEC_FRAC=$F) ====================="
  rm -rf work/runs/gunting_pisau_v7 work/runs/gunting_pisau_v7_test
  python train_v7.py --stage build --prepared upload_v7/primary_v7 --sec-frac "$F" \
         --neg-ratio "$NEG_RATIO" --pisau-os "$PISAU_OS"
  python train_v7.py --stage train --epochs "$EPOCHS" --batch "$BATCH" --workers "$WORKERS" --cache ram
  python train_v7.py --stage test 2>&1 | tee "hasil_v7_test_$T.txt"
  mkdir -p "$RES/$T"
  cp -r work/runs/gunting_pisau_v7 "$RES/$T/train"
  if [ -d work/runs/gunting_pisau_v7_test ]; then cp -r work/runs/gunting_pisau_v7_test "$RES/$T/test"; fi   # run final: tanpa test
  cp work/yolov5n_gunting_pisau_v7.onnx "$RES/$T/yolov5n_gunting_pisau_v7_$T.onnx"
  mv "hasil_v7_test_$T.txt" "$RES/$T/test.txt"
  tar czf "$RES.tgz" "$RES"                      # diperbarui tiap run: hasil A bisa diambil sebelum B selesai
done
echo "SELESAI -> $W/$RES.tgz"
