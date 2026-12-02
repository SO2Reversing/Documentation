#pragma once
#include <vector>
#include <cstring>
template<class T> class Index {
public:
    std::vector<T> v;
    T *begin() { return v.data(); }
    const T *begin() const { return v.data(); }
    T *end() { return v.data() + v.size(); }
    int len() const { return (int)v.size(); }
    void insert(int pos, int n) { v.insert(v.begin() + (pos < 0 ? v.size() : pos), n, T()); }
    void resize(int n) { v.resize(n); }
    void clear() { v.clear(); }
    T &operator[](int i) { return v[i]; }
    explicit operator bool() const { return !v.empty(); }
};
