#!/usr/bin/env bash
# Training v6 (gunting + pisau: v5 tanpa pisau + sajam v6/S009 + sekunder + hard negative) di server GPU Linux.
#   export ROBOFLOW_API_KEY=...        # dipakai untuk mengunduh dataset gunting & pisau sekunder di guardian/work/raw
#   bash remote_train_v6.sh v6_upload.zip 2>&1 | tee train_v6.log
# Hasil: guardian/hasil_v6.tgz. Opsi env: EPOCHS (150), BATCH (64), WORKERS (min(nproc, 8)), OVERSAMPLE (1), NEG_RATIO (0.5).
set -euo pipefail
for v in /venv/main/bin/activate /opt/conda/bin/activate; do
  if [ -f "$v" ] && ! command -v python >/dev/null; then source "$v"; fi
done
command -v python >/dev/null || { echo "python tidak ditemukan; aktifkan venv dulu"; exit 1; }
ZIP=$(realpath "${1:-v6_upload.zip}")
EPOCHS=${EPOCHS:-150}; BATCH=${BATCH:-64}; OVERSAMPLE=${OVERSAMPLE:-1}; NEG_RATIO=${NEG_RATIO:-0.5}
N=$(nproc); WORKERS=${WORKERS:-$(( N < 8 ? N : 8 ))}

if command -v apt-get >/dev/null && ! ldconfig -p | grep -q libGL.so.1; then
  apt-get update -qq && apt-get install -y -qq libgl1 libglib2.0-0 >/dev/null
fi

W=${W:-/guardian}
mkdir -p "$W"
rm -rf "$W/upload_v6"
python -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" "$ZIP" "$W/upload_v6"
cp "$W/upload_v6/train_v6.py" "$W/upload_v6/train_v5.py" "$W/"
cd "$W"
nvidia-smi -L
test -d yolov5 || git clone -q https://github.com/ultralytics/yolov5
git -C yolov5 fetch -q origin 2>/dev/null || true
git -C yolov5 checkout -q 33ae15ef99bd04ce1d3f12155b8a85f355d73351   # versi terkunci (ultralytics baru ubah intersect_dicts)
python -m pip install -q -r yolov5/requirements.txt albumentations roboflow onnx onnxruntime onnxslim "ultralytics==8.4.220"
python -c "import torch; assert torch.cuda.is_available(), 'GPU tidak terbaca'; print('torch', torch.__version__, torch.cuda.get_device_name(0))"

python train_v6.py --stage build --prepared upload_v6/primary_v6 --oversample "$OVERSAMPLE" --neg-ratio "$NEG_RATIO"
python train_v6.py --stage train --epochs "$EPOCHS" --batch "$BATCH" --workers "$WORKERS" --cache ram
python train_v6.py --stage test

rm -rf hasil_v6 && mkdir hasil_v6
cp -r work/runs/gunting_pisau_v6 hasil_v6/train
cp -r work/runs/gunting_pisau_v6_test hasil_v6/test
cp work/yolov5n_gunting_pisau_v6.onnx hasil_v6/
tar czf hasil_v6.tgz hasil_v6
echo "SELESAI -> $W/hasil_v6.tgz"
