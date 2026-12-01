const productImages = {
  electronics: "/images/products/electronics.jpg",
  headphones: "/images/products/headphones.jpg",
  footwear: "/images/products/footwear.jpg",
  grocery: "/images/products/grocery.jpg",
  clothing: "/images/products/clothing.jpg",
  home: "/images/products/home.jpg",
  beauty: "/images/products/beauty.jpg",
};

export function productImageForCategory(category) {
  return productImages[category?.toLowerCase()] || productImages.home;
}
