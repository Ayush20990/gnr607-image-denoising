"""Shareable Streamlit interface for the GNR607 denoising experiment."""
from pathlib import Path
import base64
import hashlib
import io
import streamlit as st
from PIL import Image
from ui_app import process

ROOT=Path(__file__).resolve().parent
st.set_page_config(page_title='GNR607 · Denoising Lab',page_icon='🛰️',layout='wide')
st.markdown('''<style>.stApp{background:#f7f5f0}h1,h2,h3{color:#15263c}div[data-testid="stMetric"]{background:white;padding:15px;border-radius:8px}section[data-testid="stSidebar"]{background:#edf0f2}.block-container{padding-top:2rem}</style>''',unsafe_allow_html=True)
st.caption('GNR 607 / PRINCIPLES OF SATELLITE IMAGE PROCESSING')
st.title('Denoising Lab')
st.write('Compare **k-nearest-neighbour smoothing** and **simple averaging** on your own image. Both filters receive the same input and use the same window.')

examples={
    'Satellite · farmland':ROOT/'experiments/satellite/data/farmland.png',
    'Satellite · urban':ROOT/'experiments/satellite/data/urban.png',
    'Photograph · grayscale':ROOT/'experiments/photographs/data/camera.png',
    'Photograph · colour':ROOT/'experiments/photographs/data/astronaut.png',
}
with st.sidebar:
    st.header('Set up your experiment')
    source=st.radio('Image source',['Upload an image','Try a sample'],key='source')
    raw=None
    if source=='Upload an image':
        upload=st.file_uploader('Choose an 8-bit image',type=['png','jpg','jpeg','webp','bmp','tif','tiff'])
        if upload is not None: raw=upload.getvalue()
        st.caption('Up to 16 MB / 16 million pixels. Transparent pixels are composited on white. High-bit-depth scientific images are not supported here.')
    else:
        example=st.selectbox('Sample image',list(examples))
        raw=examples[example].read_bytes()
        if example.startswith('Satellite'):
            st.caption('Contains modified Copernicus Sentinel data (2016), processed by ESA. Crops/derivatives: CC BY-SA 3.0 IGO. False-colour display composite, not raw spectral bands.')
        else:st.caption('scikit-image sample data. Camera: Lav Varshney; astronaut Eileen Collins: NASA. Public-domain images.')
    mode_label=st.selectbox('Mode',['Add uniform noise and measure MSE','Filter an already-noisy image'])
    simulation=mode_label.startswith('Add')
    mode='simulation' if simulation else 'direct'
    window=st.selectbox('Window size',[3,5,7,9],format_func=lambda n:f'{n} × {n}',key='window')
    # Changing the window always leaves a valid k.
    if st.session_state.get('k',7)>window**2:st.session_state.k=window**2
    k=st.number_input('KNN neighbours (k)',min_value=1,max_value=window**2,value=min(7,window**2),step=1,key='k')
    st.caption(f'Mean averages all {window**2} values. KNN selects {k} from the same window, including the centre.')
    levels=[0]
    if simulation:
        choice=st.selectbox('Noise standard deviation',['All three: 5%, 10%, 20%','5%','10%','20%'])
        levels=[5,10,20] if choice.startswith('All') else [int(choice[:-1])]
    seed=st.number_input('Random seed',min_value=0,max_value=4294967295,value=607,step=1,disabled=not simulation)
    size=st.selectbox('Maximum processing side',[256,512,768],index=1,format_func=lambda n:f'{n} pixels')
    st.caption('Larger images are resized proportionally before processing; smaller images are not enlarged. One seed per level; k and window stay fixed.')
    run=st.button('Apply both filters',type='primary',use_container_width=True,disabled=raw is None)
    if st.button('Clear results'):st.session_state.pop('result',None)

fingerprint=(hashlib.sha256(raw).hexdigest() if raw else None,mode,window,k,tuple(levels),seed,size)
if run:
    st.session_state.pop('result',None)
    if len(raw)>16*1024*1024:st.error('Choose an image no larger than 16 MB.')
    else:
        with st.spinner('Applying both filters and preparing your download. Large images/windows take longer…'):
            try:
                r=process({'image':'data:application/octet-stream;base64,'+base64.b64encode(raw).decode(),
                           'mode':mode,'window':int(window),'k':int(k),'levels':levels,'seed':int(seed),'max_side':size})
                r['zip_bytes']=base64.b64decode(r.pop('download'))
                st.session_state.result=r;st.session_state.result_fingerprint=fingerprint
            except (ValueError,TypeError) as exc:st.error(str(exc))
            except Exception:st.error('Processing failed. Please try a smaller image or window.')

r=st.session_state.get('result')
if r:
    if fingerprint!=st.session_state.get('result_fingerprint'):
        st.warning('These are the previous results. Click “Apply both filters” to use your changed image or settings.')
    st.subheader('Results')
    st.caption(f"Processed {r['width']} × {r['height']} pixels · {r['channels']} channel(s) · window {r['window']} × {r['window']} · k = {r['k']} · seed {r['seed']}")
    if r['resized']:st.info(f"Resized from {r['original_size'][0]} × {r['original_size'][1]} before the experiment. MSE uses this resized reference.")
    view=st.radio('Comparison view',['Full images','Enlarged centre crop'],horizontal=True)
    zoom=view.startswith('Enlarged');key='crops' if zoom else 'images'
    st.caption(f"Every panel uses the same {'central '+str(r['crop_side'])+' × '+str(r['crop_side'])+' region' if zoom else 'full image'} and fixed 0–255 display scale. MSE always refers to the full processed image.")
    if r['mode']=='simulation':
        st.dataframe([{'Noise SD':str(a['level'])+'%','Noisy MSE':round(a['mse']['input'],3),
                       'KNN MSE':round(a['mse']['knn'],3),'Mean MSE':round(a['mse']['mean'],3)} for a in r['runs']],hide_index=True,use_container_width=True)
    else:st.info('No clean reference was supplied, so restoration MSE is unavailable. No extra noise was added.')
    for a in r['runs']:
        st.markdown(f"### {str(a['level'])+'% uniform noise' if r['mode']=='simulation' else 'Direct filtering'}")
        pairs=[('input','Uploaded image'),('knn',f"KNN · k = {r['k']}"),('mean',f"Mean · {r['window']} × {r['window']}")]
        if r['mode']=='simulation':pairs=[('original','Original reference'),('input','Noisy input')]+pairs[1:]
        for col,(name,label) in zip(st.columns(len(pairs)),pairs):
            with col:
                st.markdown(f'**{label}**')
                image=Image.open(io.BytesIO(base64.b64decode(a[key][name].split(',',1)[1])))
                if zoom:image=image.resize((768,768),Image.Resampling.NEAREST)
                st.image(image,use_container_width=True)
                if name!='original' and r['mode']=='simulation':st.caption(f"MSE: {a['mse'][name]:.3f}")
        if r['mode']=='simulation':
            st.caption('Noise σ by channel: '+', '.join(f'{v:.2f}' for v in a['sigma']))
            if min(a['mse']['knn'],a['mse']['mean'])>a['mse']['input']:
                st.warning('Both filters increase MSE here. Smoothing can damage real detail more than it removes weak noise.')
    st.download_button('Download images, scores and settings',data=r['zip_bytes'],file_name='GNR607_denoising_results.zip',mime='application/zip',use_container_width=True)
else:
    st.info('Upload an image, or choose “Try a sample” in the sidebar. Then click “Apply both filters”.')
    a,b=st.columns(2)
    with a:
        st.markdown('### Mean filtering')
        st.write('Average every value in a local window. This can reduce random noise, but it may blur boundaries and fine structures.')
    with b:
        st.markdown('### KNN smoothing')
        st.write('Average only the k intensities closest to the noisy centre. This can preserve boundaries, but centre noise can mislead the selection.')

with st.expander('Methodology, limitations and image sources'):
    st.markdown('''**Simulation:** the uploaded image is the reference. For each channel, σ = p × its original mean; noise is uniform on [−√3σ,+√3σ]. The same seeded random pattern is scaled across levels. One realization per level is reported, not a three-trial average.

**Fair comparison:** fixed user-selected k and window across every selected noise level. Both methods read the same unchanged input, with replicated borders and separate output arrays. KNN uses intensity distance, with stable row-major ties and the centre included. It is not a trained classifier.

**MSE:** average squared error over the entire processed reference and all channels. No clipping before filtering/scoring. Only displayed/exported PNGs are rounded and clipped to 0–255. Downloaded NPZ files retain floating-point values. A lower MSE does not guarantee better perceived sharpness.

**Direct mode:** filters the upload without adding noise. Without a clean reference, no restoration MSE is reported.

**Uploads:** on a hosted app, images are sent to the Streamlit server for processing. This app does not write uploads to disk or share them between sessions. Results and download bytes are retained in your session until cleared or the session ends. Do not upload sensitive imagery to a public demonstration.

**Satellite samples:** [ESA — The Netherlands](https://www.esa.int/ESA_Multimedia/Images/2019/10/The_Netherlands). Contains modified Copernicus Sentinel data (2016), processed by ESA. Crops and filtered derivatives: [CC BY-SA 3.0 IGO](https://creativecommons.org/licenses/by-sa/3.0/igo/). These are false-colour display composites, not raw calibrated reflectance.

**Photograph samples:** [scikit-image data](https://scikit-image.org/docs/stable/api/skimage.data.html). Camera contributed by Lav Varshney; astronaut Eileen Collins image by NASA. Public domain.
''')
st.caption('GNR607 · Uniform-noise removal · Source: github.com/Ayush20990/gnr607-image-denoising')
