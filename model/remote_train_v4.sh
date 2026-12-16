#!/usr/bin/env bash
# Training v4 (1 kelas gunting: rekaman sendiri + gunting sekunder + hard negative) di server GPU Linux.
#   export ROBOFLOW_API_KEY=...        # dipakai untuk mengunduh dataset gunting sekunder di guardian/work/raw
#   bash remote_train_v4.sh v4_upload.zip 2>&1 | tee train_v4.log
# Hasil: guardian/hasil_v4.tgz. Opsi env: EPOCHS (150), BATCH (64), WORKERS (min(nproc, 8)), OVERSAMPLE (2), NEG_RATIO (0.7).
set -euo pipefail
for v in /venv/main/bin/activate /opt/conda/bin/activate; do
  if [ -f "$v" ] && ! command -v python >/dev/null; then source "$v"; fi
done
command -v python >/dev/null || { echo "python tidak ditemukan; aktifkan venv dulu"; exit 1; }
ZIP=$(realpath "${1:-v4_upload.zip}")
EPOCHS=${EPOCHS:-150}; BATCH=${BATCH:-64}; OVERSAMPLE=${OVERSAMPLE:-2}; NEG_RATIO=${NEG_RATIO:-0.7}
N=$(nproc); WORKERS=${WORKERS:-$(( N < 8 ? N : 8 ))}

if command -v apt-get >/dev/null && ! ldconfig -p | grep -q libGL.so.1; then
  apt-get update -qq && apt-get install -y -qq libgl1 libglib2.0-0 >/dev/null
fi

W=${W:-/guardian}
mkdir -p "$W"
rm -rf "$W/upload_v4"
python -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" "$ZIP" "$W/upload_v4"
cp "$W/upload_v4/train_v4.py" "$W/"
cd "$W"
nvidia-smi -L
test -d yolov5 || git clone -q https://github.com/ultralytics/yolov5
python -m pip install -q -r yolov5/requirements.txt albumentations roboflow onnx onnxruntime onnxslim
python -c "import torch; assert torch.cuda.is_available(), 'GPU tidak terbaca'; print('torch', torch.__version__, torch.cuda.get_device_name(0))"

python train_v4.py --stage build --prepared upload_v4/primary_v3 --oversample "$OVERSAMPLE" --neg-ratio "$NEG_RATIO"
python train_v4.py --stage train --epochs "$EPOCHS" --batch "$BATCH" --workers "$WORKERS" --cache ram
python train_v4.py --stage test

rm -rf hasil_v4 && mkdir hasil_v4
cp -r work/runs/gunting_v4 hasil_v4/train
cp -r work/runs/gunting_v4_test hasil_v4/test
cp work/yolov5n_gunting.onnx hasil_v4/
tar czf hasil_v4.tgz hasil_v4
echo "SELESAI -> $W/hasil_v4.tgz"
