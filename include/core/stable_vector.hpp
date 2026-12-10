/**
 * @file include/core/stable_vector.hpp
 * @brief Heap-stable sequence container and CRTP sequence mixin shared across AST domains.
 *
 * Copyright (c) 2026 Błażej Chojnacki <blazej.chojnacki@outlook.com>
 * Part of the Lord of the Mods (lotm) project.
 * SPDX-License-Identifier: GPL-3.0-or-later
 */

#pragma once

#include <algorithm>
#include <compare>
#include <cstddef>
#include <initializer_list>
#include <iterator>
#include <memory>
#include <stdexcept>
#include <type_traits>
#include <utility>
#include <vector>

namespace lotm::core {

    /**
     * @brief Heap-stable sequence container that preserves element memory addresses across
     *        reallocations, insertions, positional moves, and in-place replacements.
     */
    template <typename T>
    class StableVector {
    public:
        using value_type = T;
        using size_type = std::size_t;
        using difference_type = std::ptrdiff_t;
        using reference = T&;
        using const_reference = const T&;
        using pointer = T*;
        using const_pointer = const T*;

        template <bool IsConst>
        class Iterator {
        public:
            using VecIter = std::conditional_t<
                IsConst,
                typename std::vector<std::unique_ptr<T>>::const_iterator,
                typename std::vector<std::unique_ptr<T>>::iterator
            >;
            using iterator_category = std::random_access_iterator_tag;
            using iterator_concept = std::random_access_iterator_tag;
            using value_type = T;
            using difference_type = std::ptrdiff_t;
            using pointer = std::conditional_t<IsConst, const T*, T*>;
            using reference = std::conditional_t<IsConst, const T&, T&>;

            Iterator() noexcept = default;
            explicit Iterator(VecIter it) noexcept : it_(it) {}

            template <bool WasConst, typename = std::enable_if_t<IsConst && !WasConst>>
            Iterator(const Iterator<WasConst>& other) noexcept : it_(other.base()) {}

            [[nodiscard]] VecIter base() const noexcept { return it_; }

            [[nodiscard]] reference operator*() const noexcept { return **it_; }
            [[nodiscard]] pointer operator->() const noexcept { return it_->get(); }
            [[nodiscard]] reference operator[](difference_type n) const noexcept { return *it_[n]; }

            Iterator& operator++() noexcept { ++it_; return *this; }
            Iterator operator++(int) noexcept { Iterator tmp = *this; ++it_; return tmp; }
            Iterator& operator--() noexcept { --it_; return *this; }
            Iterator operator--(int) noexcept { Iterator tmp = *this; --it_; return tmp; }

            Iterator& operator+=(difference_type n) noexcept { it_ += n; return *this; }
            Iterator& operator-=(difference_type n) noexcept { it_ -= n; return *this; }

            [[nodiscard]] friend Iterator operator+(Iterator it, difference_type n) noexcept { return Iterator(it.it_ + n); }
            [[nodiscard]] friend Iterator operator+(difference_type n, Iterator it) noexcept { return Iterator(it.it_ + n); }
            [[nodiscard]] friend Iterator operator-(Iterator it, difference_type n) noexcept { return Iterator(it.it_ - n); }
            [[nodiscard]] friend difference_type operator-(const Iterator& a, const Iterator& b) noexcept { return a.it_ - b.it_; }

            [[nodiscard]] friend bool operator==(const Iterator& a, const Iterator& b) noexcept { return a.it_ == b.it_; }
            [[nodiscard]] friend auto operator<=>(const Iterator& a, const Iterator& b) noexcept { return a.it_ <=> b.it_; }

        private:
            VecIter it_{};
        };

        using iterator = Iterator<false>;
        using const_iterator = Iterator<true>;
        using reverse_iterator = std::reverse_iterator<iterator>;
        using const_reverse_iterator = std::reverse_iterator<const_iterator>;

        StableVector() = default;
        ~StableVector() = default;

        StableVector(std::initializer_list<T> init) {
            elements_.reserve(init.size());
            for (const auto& item : init) {
                elements_.push_back(std::make_unique<T>(item));
            }
        }

        StableVector(std::vector<T> vec) {
            elements_.reserve(vec.size());
            for (auto& item : vec) {
                elements_.push_back(std::make_unique<T>(std::move(item)));
            }
        }

        StableVector(const StableVector& other) {
            elements_.reserve(other.elements_.size());
            for (const auto& ptr : other.elements_) {
                elements_.push_back(std::make_unique<T>(*ptr));
            }
        }

        StableVector& operator=(const StableVector& other) {
            if (this != &other) {
                retire_active();
                elements_.reserve(other.elements_.size());
                for (const auto& ptr : other.elements_) {
                    elements_.push_back(std::make_unique<T>(*ptr));
                }
            }
            return *this;
        }

        StableVector(StableVector&& other) noexcept = default;

        StableVector& operator=(StableVector&& other) noexcept {
            if (this != &other) {
                retire_active();
                for (auto& ptr : other.retired_) {
                    if (ptr) {
                        retired_.push_back(std::move(ptr));
                    }
                }
                other.retired_.clear();
                elements_ = std::move(other.elements_);
            }
            return *this;
        }

        [[nodiscard]] size_type size() const noexcept { return elements_.size(); }
        [[nodiscard]] bool empty() const noexcept { return elements_.empty(); }
        void reserve(size_type n) { elements_.reserve(n); }

        void clear() {
            retire_active();
        }

        void push_back(const T& value) {
            elements_.push_back(std::make_unique<T>(value));
        }

        void push_back(T&& value) {
            elements_.push_back(std::make_unique<T>(std::move(value)));
        }

        template <typename... Args>
        reference emplace_back(Args&&... args) {
            return *elements_.emplace_back(std::make_unique<T>(std::forward<Args>(args)...));
        }

        /**
         * @brief Inserts a new element at `index` without reallocating or retiring existing siblings.
         */
        void insert_at(size_type index, T value) {
            const size_type clamped = std::min(index, elements_.size());
            elements_.insert(
                elements_.begin() + static_cast<difference_type>(clamped),
                std::make_unique<T>(std::move(value))
            );
        }

        /**
         * @brief Extracts the owned element pointer at `index` without retiring it, preserving its address.
         * @throws std::out_of_range If `index >= size()`.
         */
        [[nodiscard]] std::unique_ptr<T> extract_ptr_at(size_type index) {
            if (index >= elements_.size()) {
                throw std::out_of_range("StableVector::extract_ptr_at index out of range.");
            }
            std::unique_ptr<T> extracted = std::move(elements_[index]);
            elements_.erase(elements_.begin() + static_cast<difference_type>(index));
            return extracted;
        }

        /**
         * @brief Inserts an existing heap-allocated element pointer at `index` (clamped to `size()`).
         * @throws std::invalid_argument If `ptr` is null.
         */
        void insert_ptr_at(size_type index, std::unique_ptr<T> ptr) {
            if (!ptr) {
                throw std::invalid_argument("StableVector::insert_ptr_at cannot insert a null pointer.");
            }
            const size_type clamped = std::min(index, elements_.size());
            elements_.insert(
                elements_.begin() + static_cast<difference_type>(clamped),
                std::move(ptr)
            );
        }

        void replace_at(size_type index, T value) {
            if (elements_[index]) {
                retired_.push_back(std::move(elements_[index]));
            }
            elements_[index] = std::make_unique<T>(std::move(value));
        }

        void erase_at(size_type index) {
            if (elements_[index]) {
                retired_.push_back(std::move(elements_[index]));
            }
            elements_.erase(elements_.begin() + static_cast<difference_type>(index));
        }

        /**
         * @brief Returns a detached value copy of element `index` while retiring the removed slot safely.
         */
        [[nodiscard]] T pop_at(size_type index) {
            T detached = *elements_[index];
            erase_at(index);
            return detached;
        }

        /**
         * @brief Moves the element at `from_index` to `to_index` in-place, preserving every element's address.
         */
        void move_element(size_type from_index, size_type to_index) noexcept {
            if (from_index == to_index) {
                return;
            }
            if (from_index < to_index) {
                std::rotate(
                    elements_.begin() + static_cast<difference_type>(from_index),
                    elements_.begin() + static_cast<difference_type>(from_index + 1),
                    elements_.begin() + static_cast<difference_type>(to_index + 1)
                );
            }
            else {
                std::rotate(
                    elements_.begin() + static_cast<difference_type>(to_index),
                    elements_.begin() + static_cast<difference_type>(from_index),
                    elements_.begin() + static_cast<difference_type>(from_index + 1)
                );
            }
        }

        void assign_from(std::vector<T> vec) {
            retire_active();
            elements_.reserve(vec.size());
            for (auto& item : vec) {
                elements_.push_back(std::make_unique<T>(std::move(item)));
            }
        }

        [[nodiscard]] reference operator[](size_type index) noexcept { return *elements_[index]; }
        [[nodiscard]] const_reference operator[](size_type index) const noexcept { return *elements_[index]; }

        [[nodiscard]] reference front() noexcept { return *elements_.front(); }
        [[nodiscard]] const_reference front() const noexcept { return *elements_.front(); }
        [[nodiscard]] reference back() noexcept { return *elements_.back(); }
        [[nodiscard]] const_reference back() const noexcept { return *elements_.back(); }

        [[nodiscard]] iterator begin() noexcept { return iterator(elements_.begin()); }
        [[nodiscard]] iterator end() noexcept { return iterator(elements_.end()); }
        [[nodiscard]] const_iterator begin() const noexcept { return const_iterator(elements_.begin()); }
        [[nodiscard]] const_iterator end() const noexcept { return const_iterator(elements_.end()); }
        [[nodiscard]] const_iterator cbegin() const noexcept { return const_iterator(elements_.cbegin()); }
        [[nodiscard]] const_iterator cend() const noexcept { return const_iterator(elements_.cend()); }

        [[nodiscard]] reverse_iterator rbegin() noexcept { return reverse_iterator(end()); }
        [[nodiscard]] reverse_iterator rend() noexcept { return reverse_iterator(begin()); }
        [[nodiscard]] const_reverse_iterator rbegin() const noexcept { return const_reverse_iterator(end()); }
        [[nodiscard]] const_reverse_iterator rend() const noexcept { return const_reverse_iterator(begin()); }
        [[nodiscard]] const_reverse_iterator crbegin() const noexcept { return const_reverse_iterator(cend()); }
        [[nodiscard]] const_reverse_iterator crend() const noexcept { return const_reverse_iterator(cbegin()); }

        [[nodiscard]] bool operator==(const StableVector& other) const {
            if (elements_.size() != other.elements_.size()) {
                return false;
            }
            for (size_type i = 0; i < elements_.size(); ++i) {
                if (!(*elements_[i] == *other.elements_[i])) {
                    return false;
                }
            }
            return true;
        }

    private:
        void retire_active() {
            retired_.reserve(retired_.size() + elements_.size());
            for (auto& ptr : elements_) {
                if (ptr) {
                    retired_.push_back(std::move(ptr));
                }
            }
            elements_.clear();
        }

        std::vector<std::unique_ptr<T>> elements_{};
        std::vector<std::unique_ptr<T>> retired_{};
    };

    /**
     * @brief CRTP mixin providing standard sequence operations over an underlying StableVector member.
     */
    template <typename Derived, typename ElementT>
    struct SequenceMixin {
        using value_type = ElementT;
        using size_type = std::size_t;
        using iterator = typename StableVector<ElementT>::iterator;
        using const_iterator = typename StableVector<ElementT>::const_iterator;

        [[nodiscard]] std::size_t size() const noexcept { return storage().size(); }
        [[nodiscard]] bool empty() const noexcept { return storage().empty(); }

        void append(ElementT item) { storage().push_back(std::move(item)); }
        void insert(std::size_t index, ElementT item) { storage().insert_at(index, std::move(item)); }
        [[nodiscard]] ElementT pop(std::size_t index) { return storage().pop_at(index); }
        void move(std::size_t from_index, std::size_t to_index) noexcept { storage().move_element(from_index, to_index); }
        void clear() { storage().clear(); }

        [[nodiscard]] ElementT& operator[](std::size_t index) noexcept { return storage()[index]; }
        [[nodiscard]] const ElementT& operator[](std::size_t index) const noexcept { return storage()[index]; }

        [[nodiscard]] iterator begin() noexcept { return storage().begin(); }
        [[nodiscard]] iterator end() noexcept { return storage().end(); }
        [[nodiscard]] const_iterator begin() const noexcept { return storage().begin(); }
        [[nodiscard]] const_iterator end() const noexcept { return storage().end(); }
        [[nodiscard]] const_iterator cbegin() const noexcept { return storage().cbegin(); }
        [[nodiscard]] const_iterator cend() const noexcept { return storage().cend(); }

        [[nodiscard]] constexpr bool operator==(const SequenceMixin&) const noexcept = default;

    private:
        [[nodiscard]] constexpr StableVector<ElementT>& storage() noexcept {
            auto& self = static_cast<Derived&>(*this);
            if constexpr (requires { (self.items); }) {
                return self.items;
            }
            else {
                return self.entries;
            }
        }

        [[nodiscard]] constexpr const StableVector<ElementT>& storage() const noexcept {
            const auto& self = static_cast<const Derived&>(*this);
            if constexpr (requires { (self.items); }) {
                return self.items;
            }
            else {
                return self.entries;
            }
        }
    };

} // namespace lotm::core
