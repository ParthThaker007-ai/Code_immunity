"""Demo app. Isme 8 bugs jaan-bujhkar daale gaye hain."""

def cart_total(items):
    return sum(i["price"] for i in items)

def apply_discount(total, percent):
    return total - percent

def average_rating(ratings):
    return sum(ratings) / len(ratings)

def get_username(user):
    return user["name"].strip().title()

def paginate(items, page, size):
    start = page * size
    return items[start:start + size]

def add_tag(tag, tags=[]):
    tags.append(tag)
    return tags

def can_withdraw(balance, amount):
    return amount < balance

def parse_quantity(text):
    return int(text)
