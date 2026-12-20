
import { useState } from 'react';
import API from '../services/api';

function UploadCard({ setOriginalImage, setEnhancedImage }) {
  const [image, setImage] = useState(null);
  const [preview, setPreview] = useState('');
  const [loading, setLoading] = useState(false);

  const handleImage = (e) => {
    const file = e.target.files[0];

    if (!file) return;

    console.log('Image selected:', file.name);

    setImage(file);
    setEnhancedImage('');

    const url = URL.createObjectURL(file);

    setPreview(url);
    setOriginalImage(url);
  };

  const uploadImage = async () => {
    console.log('ENHANCE BUTTON CLICKED');

    if (!image) {
      alert('Please select an image');
      return;
    }

    const formData = new FormData();
    formData.append('file', image);

    setLoading(true);

    console.log('STARTING API REQUEST');
    console.log('Backend URL:', API.defaults.baseURL);
    console.log('Image name:', image.name);

    try {
      const response = await API.post('/enhance', formData);

      console.log('API STATUS:', response.status);
      console.log('API RESPONSE:', response.data);

      if (
        response.data.status === 'success' &&
        response.data.image_url
      ) {
        console.log('ENHANCED IMAGE URL:', response.data.image_url);

        setEnhancedImage(response.data.image_url);

        alert('Image enhanced successfully!');
      } else {
        throw new Error(
          'Backend did not return a valid enhanced image URL'
        );
      }

    } catch (err) {
      console.error('ENHANCEMENT ERROR:', err);
      console.error('ERROR MESSAGE:', err.message);
      console.error('BACKEND RESPONSE:', err.response?.data);

      alert(
        err.response?.data?.detail ||
        err.message ||
        'Enhancement failed. Please try again.'
      );

    } finally {
      setLoading(false);
      console.log('ENHANCEMENT PROCESS FINISHED');
    }
  };

  return (
    <div className="glass-card">
      <h2>✨ AI Enhancement Studio</h2>

      <div className="upload-zone">
        <div className="upload-icon-large">☁️</div>

        <h3>Drag & Drop Your Image</h3>

        <p>
          PNG • JPG • JPEG • High Resolution Recommended
        </p>

        <input
          type="file"
          accept="image/*"
          onChange={handleImage}
        />
      </div>

      {preview && (
        <div className="preview-box">
          <img src={preview} alt="Original Preview" />
        </div>
      )}

      {image && (
        <div className="file-meta">
          <span>📄 {image.name}</span>
          <span>
            📦 {(image.size / 1024).toFixed(1)} KB
          </span>
        </div>
      )}

      <button
        className="primary-action"
        onClick={uploadImage}
        disabled={loading}
      >
        {loading
          ? '🤖 AI Processing...'
          : '🚀 Enhance Image'}
      </button>

      {loading && (
        <div className="loader-section">
          <div className="loader"></div>
          <p>
            Analyzing → Restoring → Upscaling → Finalizing
          </p>
        </div>
      )}
    </div>
  );
}

export default UploadCard;
