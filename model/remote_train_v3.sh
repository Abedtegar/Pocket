#!/usr/bin/env bash
# Training v3 (pisau sekunder + gunting rekaman sendiri) di server GPU Linux.
#   export ROBOFLOW_API_KEY=...        # hanya dipakai bila dataset pisau belum ada di guardian/work/raw
#   bash remote_train_v3.sh v3_upload.zip 2>&1 | tee train_v3.log
# Hasil: guardian/hasil_v3.tgz. Opsi env: EPOCHS (150), BATCH (64), WORKERS (min(nproc, 8)), OVERSAMPLE (2).
set -euo pipefail
for v in /venv/main/bin/activate /opt/conda/bin/activate; do
  if [ -f "$v" ] && ! command -v python >/dev/null; then source "$v"; fi
done
command -v python >/dev/null || { echo "python tidak ditemukan; aktifkan venv dulu"; exit 1; }
ZIP=$(realpath "${1:-v3_upload.zip}")
EPOCHS=${EPOCHS:-150}; BATCH=${BATCH:-64}; OVERSAMPLE=${OVERSAMPLE:-2}
N=$(nproc); WORKERS=${WORKERS:-$(( N < 8 ? N : 8 ))}

if command -v apt-get >/dev/null && ! ldconfig -p | grep -q libGL.so.1; then
  apt-get update -qq && apt-get install -y -qq libgl1 libglib2.0-0 >/dev/null
fi

W=${W:-/guardian}
mkdir -p "$W"
rm -rf "$W/upload_v3"
python -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" "$ZIP" "$W/upload_v3"
cp "$W/upload_v3/train_v3.py" "$W/"
cd "$W"
nvidia-smi -L
test -d yolov5 || git clone -q https://github.com/ultralytics/yolov5
python -m pip install -q -r yolov5/requirements.txt albumentations roboflow onnx onnxruntime onnxslim
python -c "import torch; assert torch.cuda.is_available(), 'GPU tidak terbaca'; print('torch', torch.__version__, torch.cuda.get_device_name(0))"

python train_v3.py --stage build --prepared upload_v3/primary_v3 --oversample "$OVERSAMPLE"
python train_v3.py --stage train --epochs "$EPOCHS" --batch "$BATCH" --workers "$WORKERS" --cache ram
python train_v3.py --stage test

rm -rf hasil_v3 && mkdir hasil_v3
cp -r work/runs/pisau_gunting_v3 hasil_v3/train
cp -r work/runs/pisau_gunting_v3_test hasil_v3/test
cp work/yolov5n_pisau_gunting.onnx hasil_v3/
tar czf hasil_v3.tgz hasil_v3
echo "SELESAI -> $W/hasil_v3.tgz"
