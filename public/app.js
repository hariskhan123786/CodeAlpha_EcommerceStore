const $ = (id) => document.getElementById(id);
const money = (n) => 'Rs ' + Number(n).toLocaleString('en-PK');
const esc = (v) => String(v ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let products = [], activeCategory = 'All', cart = JSON.parse(localStorage.getItem('velora_cart') || '[]');
let user = JSON.parse(localStorage.getItem('velora_user') || 'null');
let token = localStorage.getItem('velora_token') || '';
let authMode = 'login', detailQty = 1, detailProduct = null;

const ICONS = {
  headphones:'<path d="M4 15v-2a8 8 0 0 1 16 0v2"/><rect x="3" y="14" width="4" height="7" rx="2"/><rect x="17" y="14" width="4" height="7" rx="2"/>',
  watch:'<rect x="7" y="6" width="10" height="12" rx="3"/><path d="M10 6l.6-3h2.8L14 6M10 18l.6 3h2.8L14 18M12 9v3l2 1"/>',
  keyboard:'<rect x="2" y="7" width="20" height="10" rx="2"/><path d="M6 11h.01M10 11h.01M14 11h.01M18 11h.01M7 14.5h10"/>',
  backpack:'<path d="M7 21v-9a5 5 0 0 1 10 0v9z"/><path d="M9 21v-5h6v5M9.5 8a2.5 2.5 0 0 1 5 0"/>',
  lamp:'<path d="M9 3h6l3 7H6z"/><path d="M12 10v8M8 21h8M12 18v3"/>',
  earbuds:'<path d="M7 4a3 3 0 0 1 3 3v5a3 3 0 0 1-6 0V9a5 5 0 0 1 3-5zM17 4a3 3 0 0 0-3 3v5a3 3 0 0 0 6 0V9a5 5 0 0 0-3-5z"/>',
  mouse:'<rect x="7" y="3" width="10" height="18" rx="5"/><path d="M12 7v3"/>',
  bottle:'<path d="M10 2h4M10 5c-1.5 1-2 2.5-2 5v9a2 2 0 0 0 2 2h4a2 2 0 0 0 2-2v-9c0-2.5-.5-4-2-5"/><path d="M8 13h8"/>',
  speaker:'<rect x="6" y="3" width="12" height="18" rx="3"/><circle cx="12" cy="14" r="3.5"/><circle cx="12" cy="7.5" r="1"/>',
  camera:'<rect x="3" y="7" width="13" height="11" rx="2"/><path d="M16 10l5-3v11l-5-3"/><circle cx="9.5" cy="12.5" r="2.5"/>',
  chair:'<path d="M7 3v9M7 12h10v4M17 12v9M7 16v5M12 16v3M8 21h8"/>',
  hub:'<rect x="3" y="9" width="18" height="6" rx="3"/><path d="M7 12h.01M11 12h.01M15 12h4"/>',
  box:'<path d="M3 8l9-5 9 5v8l-9 5-9-5z"/><path d="M3 8l9 5 9-5M12 13v8"/>'
};
function visual(p) {
  return `<div class="visual" style="background:radial-gradient(120% 120% at 30% 20%,hsl(${p.hue} 45% 90%),hsl(${p.hue} 38% 74%) 70%)">
    <svg viewBox="0 0 24 24" fill="none" stroke="hsl(${p.hue} 45% 30%)" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">${ICONS[p.icon] || ICONS.box}</svg>
    <span class="cat-tag">${esc(p.category)}</span>${p.stock <= 15 ? `<span class="stock-tag">Only ${p.stock} left</span>` : ''}</div>`;
}
function toast(msg) { const t = $('toast'); t.textContent = msg; t.classList.remove('hidden'); setTimeout(() => t.classList.add('hidden'), 2600); }
async function api(path, options = {}) {
  const res = await fetch(path, { ...options, headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: 'Bearer ' + token } : {}), ...(options.headers || {}) } });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || 'Something went wrong.');
  return data;
}

function showView(name) {
  for (const v of ['shop','detail','checkout','orders','success']) $('view-' + v).classList.toggle('hidden', v !== name);
  window.scrollTo({ top: 0, behavior: 'smooth' });
  if (name === 'orders') loadOrders();
  if (name === 'checkout') renderCheckout();
}

async function loadProducts() {
  const q = new URLSearchParams({ search: $('search').value, category: activeCategory, sort: $('sort').value });
  const data = await api('/api/products?' + q);
  products = data.products;
  $('categories').innerHTML = ['All', ...data.categories].map(c =>
    `<button class="chip ${c === activeCategory ? 'active' : ''}" onclick="setCategory('${c}')">${c}</button>`).join('');
  $('productGrid').innerHTML = products.map((p,i)=>cardHtml(p,i)).join(''); observeReveals(); renderStage();
  $('emptyMsg').classList.toggle('hidden', products.length > 0);
  const hero = products[0];
  if (hero) $('heroCard').innerHTML = `${visual(hero)}<h3>${esc(hero.name)}</h3><p>${money(hero.price)} · ★ ${hero.rating}</p>`;
}
function setCategory(c) { activeCategory = c; loadProducts(); }
function cardHtml(p, i = 0) {
  const dir = i % 3 === 0 ? 'reveal-l' : i % 3 === 2 ? 'reveal-r' : 'reveal-c';
  return `<article class="product ${dir}">${visual(p)}<div class="product-body">
    <h3 onclick="openProduct(${p.id})">${esc(p.name)}</h3>
    <p class="rating">★ ${p.rating} <span class="muted">· ${p.stock} in stock</span></p>
    <p class="desc">${esc(p.description)}</p>
    <div class="price-row"><span class="price">${money(p.price)}</span>
    <button class="primary" onclick="addToCart(${p.id},1)" ${p.stock === 0 ? 'disabled' : ''}>Add to Cart</button></div>
  </div></article>`;
}

async function openProduct(id) {
  const { product, related } = await api('/api/products/' + id);
  detailProduct = product; detailQty = 1;
  $('detailContent').innerHTML = `<div class="detail">${visual(product)}<div>
    <p class="eyebrow" style="color:#ea580c">${esc(product.category.toUpperCase())}</p>
    <h1>${esc(product.name)}</h1>
    <p class="rating">★ ${product.rating} <span class="muted">· ${product.stock} in stock</span></p>
    <p class="desc" style="margin:16px 0">${esc(product.description)}</p>
    <p class="price" style="font-size:32px">${money(product.price)}</p>
    <div class="qty"><button onclick="changeQty(-1)">−</button><strong id="detailQty">1</strong><button onclick="changeQty(1)">+</button></div>
    <button class="primary big" onclick="addToCart(${product.id}, detailQty); toggleCart(true)">Add to Cart</button>
    <p class="muted" style="margin-top:16px">Free delivery on orders over Rs 5,000 · Cash on Delivery available</p>
  </div></div>`;
  $('relatedGrid').innerHTML = related.map((p,i)=>cardHtml(p,i)).join('') || '<p class="muted">No related products.</p>'; observeReveals();
  showView('detail');
}
function changeQty(d) {
  detailQty = Math.max(1, Math.min(detailProduct.stock, detailQty + d));
  $('detailQty').textContent = detailQty;
}

/* ---------- cart ---------- */
function saveCart() { localStorage.setItem('velora_cart', JSON.stringify(cart)); renderCart(); }
function addToCart(id, qty) {
  const p = products.find(x => x.id === id) || (detailProduct && detailProduct.id === id ? detailProduct : null);
  if (!p) return;
  const line = cart.find(x => x.product_id === id);
  if (line) line.quantity = Math.min(p.stock, line.quantity + qty);
  else cart.push({ product_id: id, name: p.name, price: p.price, hue: p.hue, icon: p.icon, category: p.category, stock: p.stock, quantity: qty });
  saveCart(); toast(p.name + ' added to cart');
}
function setQty(id, qty) {
  const line = cart.find(x => x.product_id === id);
  if (!line) return;
  if (qty < 1) cart = cart.filter(x => x.product_id !== id);
  else line.quantity = Math.min(line.stock, qty);
  saveCart();
}
function cartTotals() {
  const subtotal = cart.reduce((s, x) => s + x.price * x.quantity, 0);
  const delivery = cart.length === 0 || subtotal >= 5000 ? 0 : 250;
  return { subtotal, delivery, total: subtotal + delivery };
}
function renderCart() {
  $('cartCount').textContent = cart.reduce((s, x) => s + x.quantity, 0);
  $('cartItems').innerHTML = cart.length ? cart.map(x => `<div class="cart-item">${visual(x)}
    <div><h4>${esc(x.name)}</h4><p class="muted">${money(x.price)}</p>
    <div class="mini-qty"><button onclick="setQty(${x.product_id},${x.quantity - 1})">−</button><strong>${x.quantity}</strong>
    <button onclick="setQty(${x.product_id},${x.quantity + 1})">+</button></div></div>
    <button class="remove" onclick="setQty(${x.product_id},0)">Remove</button></div>`).join('')
    : '<p class="empty">Your cart is empty.</p>';
  const t = cartTotals();
  $('cartFoot').innerHTML = cart.length ? `
    <div class="summary-line"><span>Subtotal</span><span>${money(t.subtotal)}</span></div>
    <div class="summary-line"><span>Delivery</span><span>${t.delivery === 0 ? 'FREE' : money(t.delivery)}</span></div>
    <div class="summary-total"><span>Total</span><span>${money(t.total)}</span></div>
    <button class="primary big" style="margin-top:14px" onclick="goCheckout()">Checkout</button>` : '';
}
function toggleCart(open) {
  $('cartDrawer').classList.toggle('open', open);
  $('cartOverlay').classList.toggle('hidden', !open);
}
function goCheckout() {
  toggleCart(false);
  if (!user) { openAuth('login'); toast('Please log in to checkout'); return; }
  showView('checkout');
}
function renderCheckout() {
  const t = cartTotals();
  $('checkoutSummary').innerHTML = '<h3 style="margin-bottom:10px">Order Summary</h3>' +
    cart.map(x => `<div class="summary-line"><span>${esc(x.name)} × ${x.quantity}</span><span>${money(x.price * x.quantity)}</span></div>`).join('') +
    `<div class="summary-line"><span>Delivery</span><span>${t.delivery === 0 ? 'FREE' : money(t.delivery)}</span></div>
     <div class="summary-total"><span>Total</span><span>${money(t.total)}</span></div>`;
  if (user) $('co-name').value = user.name;
}
async function placeOrder(e) {
  e.preventDefault();
  $('checkoutError').textContent = '';
  try {
    const data = await api('/api/orders', { method: 'POST', body: JSON.stringify({
      items: cart.map(x => ({ product_id: x.product_id, quantity: x.quantity })),
      customer_name: $('co-name').value, phone: $('co-phone').value,
      address: $('co-address').value, city: $('co-city').value, payment_method: $('co-payment').value
    })});
    cart = []; saveCart();
    $('successContent').innerHTML = `<div class="tick">✓</div><h2>Order placed successfully!</h2>
      <p class="muted" style="margin:12px 0">Order <strong>#${data.order.id}</strong> · Total <strong>${money(data.total)}</strong><br>
      Delivery to ${esc(data.order.address)}, ${esc(data.order.city)}. We will call ${esc(data.order.phone)} to confirm.</p>
      <button class="primary" onclick="showView('orders')">View My Orders</button>
      <button class="ghost" onclick="showView('shop')">Continue Shopping</button>`;
    showView('success'); loadProducts();
  } catch (err) { $('checkoutError').textContent = err.message; }
}

/* ---------- orders ---------- */
async function loadOrders() {
  if (!user) { $('ordersList').innerHTML = '<div class="card"><p>Please log in to see your orders.</p><br><button class="primary" onclick="openAuth(\'login\')">Log In</button></div>'; return; }
  const { orders } = await api('/api/orders');
  $('ordersList').innerHTML = orders.length ? orders.map(o => `<div class="order-card">
    <div class="order-head"><strong>Order #${o.id}</strong><span class="muted">${o.created_at} UTC</span>
    <span class="status">${esc(o.status)}</span><strong>${money(o.total)}</strong></div>
    ${o.items.map(i => `<div class="summary-line"><span>${esc(i.product_name)} × ${i.quantity}</span><span>${money(i.price * i.quantity)}</span></div>`).join('')}
    <p class="muted" style="margin-top:10px">${esc(o.customer_name)} · ${esc(o.address)}, ${esc(o.city)} · ${esc(o.phone)} · ${esc(o.payment_method)}</p>
  </div>`).join('') : '<div class="card"><p>No orders yet.</p><br><button class="primary" onclick="showView(\'shop\')">Start Shopping</button></div>';
}

/* ---------- auth ---------- */
function renderAuth() {
  $('authArea').innerHTML = user
    ? `<button class="ghost" onclick="logout()">Hi, ${esc(user.name.split(' ')[0])} · Logout</button>`
    : `<button class="primary" onclick="openAuth('login')">Log In</button>`;
}
function openAuth(mode) {
  authMode = mode;
  $('authModal').classList.remove('hidden');
  $('authError').textContent = '';
  $('nameField').classList.toggle('hidden', mode === 'login');
  $('authTitle').textContent = mode === 'login' ? 'Welcome back' : 'Create your account';
  $('authSub').textContent = mode === 'login' ? 'Log in to place and track your orders.' : 'Register to start shopping in seconds.';
  $('authSubmit').textContent = mode === 'login' ? 'Log In' : 'Register';
  $('authSwitch').innerHTML = mode === 'login'
    ? `New here? <button onclick="openAuth('register')">Create account</button>`
    : `Already have an account? <button onclick="openAuth('login')">Log in</button>`;
}
function closeAuth() { $('authModal').classList.add('hidden'); }
async function submitAuth(e) {
  e.preventDefault();
  $('authError').textContent = '';
  try {
    const body = { email: $('auth-email').value, password: $('auth-password').value };
    if (authMode === 'register') body.name = $('auth-name').value;
    const data = await api('/api/auth/' + authMode, { method: 'POST', body: JSON.stringify(body) });
    token = data.token; user = data.user;
    localStorage.setItem('velora_token', token); localStorage.setItem('velora_user', JSON.stringify(user));
    closeAuth(); renderAuth(); toast('Welcome, ' + user.name);
    if (cart.length) showView('checkout');
  } catch (err) { $('authError').textContent = err.message; }
}
function logout() {
  token = ''; user = null;
  localStorage.removeItem('velora_token'); localStorage.removeItem('velora_user');
  renderAuth(); showView('shop'); toast('Logged out');
}

renderAuth(); renderCart(); loadProducts();


/* ---------- 3D scroll reveals + centre stage ---------- */
const revealIO = new IntersectionObserver((entries) => {
  for (const e of entries) if (e.isIntersecting) { e.target.classList.add('in'); e.target.style.transform = 'none'; revealIO.unobserve(e.target); }
}, { threshold: 0.12 });
function observeReveals() {
  document.querySelectorAll('.product:not(.in), .step:not(.in)').forEach(el => revealIO.observe(el));
}
let stageItems = [], stageIndex = 0, stageTimer = null;
function renderStage() {
  const top = [...products].sort((a, b) => b.rating - a.rating).slice(0, 5);
  if (!top.length) return;
  stageItems = top;
  $('stage').innerHTML = top.map((p, i) => `<div class="stage-item" data-i="${i}">${visual(p)}
    <h3>${esc(p.name)}</h3><p class="rating">★ ${p.rating} · ${esc(p.category)}</p>
    <p class="price">${money(p.price)}</p>
    <button class="primary" onclick="addToCart(${p.id},1)">Add to Cart</button></div>`).join('');
  $('stageDots').innerHTML = top.map((_, i) => `<button aria-label="Show product ${i+1}" onclick="setStage(${i})"></button>`).join('');
  setStage(Math.min(stageIndex, top.length - 1));
  clearInterval(stageTimer);
  stageTimer = setInterval(() => setStage((stageIndex + 1) % stageItems.length), 3800);
}
function setStage(i) {
  stageIndex = i;
  document.querySelectorAll('.stage-item').forEach((el, j) => {
    const off = j - i;
    el.style.transform = `translate(-50%,-50%) translateX(${off * 62}%) rotateY(${-off * 38}deg) scale(${off === 0 ? 1 : 0.78})`;
    el.style.opacity = Math.abs(off) > 1 ? '0' : off === 0 ? '1' : '0.55';
    el.style.zIndex = String(10 - Math.abs(off));
    el.style.pointerEvents = off === 0 ? 'auto' : 'none';
  });
  document.querySelectorAll('#stageDots button').forEach((d, j) => d.classList.toggle('on', j === i));
}
/* hero 3D tilt follows pointer */
const stage3d = $('heroStage');
if (stage3d) {
  stage3d.addEventListener('pointermove', (e) => {
    const r = stage3d.getBoundingClientRect();
    const x = (e.clientX - r.left) / r.width - 0.5, y = (e.clientY - r.top) / r.height - 0.5;
    $('heroCard').style.transform = `rotateY(${x * 16}deg) rotateX(${-y * 12}deg) translateZ(24px)`;
  });
  stage3d.addEventListener('pointerleave', () => { $('heroCard').style.transform = ''; });
}
observeReveals();
