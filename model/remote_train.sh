#!/usr/bin/env bash
# Training lengkap di server GPU Linux (vast.ai, RunPod, dll.).
#   export ROBOFLOW_API_KEY=...
#   bash remote_train.sh kaggle_upload.zip 2>&1 | tee train.log
# Hasil: guardian/hasil.tgz (ONNX, best.pt, grafik train + test).
# Opsi lewat env: EPOCHS (150), BATCH (64), WORKERS (min(nproc, 8)).
set -euo pipefail
# venv bawaan template (vast.ai: /venv/main) tidak aktif di shell tmux baru
for v in /venv/main/bin/activate /opt/conda/bin/activate; do
  if [ -f "$v" ] && ! command -v python >/dev/null; then source "$v"; fi
done
command -v python >/dev/null || { echo "python tidak ditemukan; aktifkan venv dulu"; exit 1; }
ZIP=$(realpath "${1:-kaggle_upload.zip}")
: "${ROBOFLOW_API_KEY:?isi dulu: export ROBOFLOW_API_KEY=...}"
EPOCHS=${EPOCHS:-150}
BATCH=${BATCH:-64}
N=$(nproc); WORKERS=${WORKERS:-$(( N < 8 ? N : 8 ))}

if command -v apt-get >/dev/null && ! ldconfig -p | grep -q libGL.so.1; then
  apt-get update -qq && apt-get install -y -qq libgl1 libglib2.0-0 >/dev/null
fi

W=$PWD/guardian
mkdir -p "$W"
python -c "import zipfile,sys; zipfile.ZipFile(sys.argv[1]).extractall(sys.argv[2])" "$ZIP" "$W/upload"
cp "$W/upload/train_local.py" "$W/upload/train_stage2.py" "$W/"
cd "$W"
nvidia-smi -L
test -d yolov5 || git clone -q https://github.com/ultralytics/yolov5
python -m pip install -q -r yolov5/requirements.txt albumentations roboflow onnx onnxruntime onnxslim
python -c "import torch; assert torch.cuda.is_available(), 'GPU tidak terbaca'; print('torch', torch.__version__, torch.cuda.get_device_name(0))"

python train_local.py --stage download
python train_local.py --stage merge
python train_stage2.py --stage prepare --prepared upload/primary
python train_stage2.py --stage train --weights yolov5n.pt --epochs "$EPOCHS" --batch "$BATCH" \
  --workers "$WORKERS" --cache ram
python train_stage2.py --stage test

rm -rf hasil && mkdir hasil
cp -r work/runs/weapon_v5n_s2_multi hasil/train
cp -r work/runs/weapon_v5n_s2_multi_test hasil/test
cp work/yolov5n_weapon_multi_s2.onnx hasil/
tar czf hasil.tgz hasil
echo "SELESAI -> $W/hasil.tgz"
